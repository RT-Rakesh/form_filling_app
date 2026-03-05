"""
Form definitions loader and matcher.

Loads structured field definitions from form_definitions.json and provides
utilities to match uploaded PDFs to known form definitions by filename,
retrieve field descriptions, and format definitions for the agent prompt.

The definitions file maps known TAL forms to grouped, annotated field
descriptions so the agent can fill fields accurately without guessing
from raw AcroForm widget names alone.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Module-level cache
# ---------------------------------------------------------------------------

_DEFINITIONS_PATH = Path(__file__).parent / "form_definitions.json"
_definitions_cache: dict[str, Any] | None = None


def _load_definitions() -> dict[str, Any]:
    """Load form_definitions.json (cached after first call)."""
    global _definitions_cache
    if _definitions_cache is not None:
        return _definitions_cache

    if not _DEFINITIONS_PATH.exists():
        print(f"[FormDefs] Warning: {_DEFINITIONS_PATH} not found")
        _definitions_cache = {}
        return _definitions_cache

    with open(_DEFINITIONS_PATH, "r", encoding="utf-8") as f:
        _definitions_cache = json.load(f)

    print(f"[FormDefs] Loaded {len(_definitions_cache)} form definition(s)")
    return _definitions_cache


def reload_definitions() -> dict[str, Any]:
    """Force-reload definitions (useful during development)."""
    global _definitions_cache
    _definitions_cache = None
    return _load_definitions()


# ---------------------------------------------------------------------------
# Filename matching
# ---------------------------------------------------------------------------

def match_form_by_filename(uploaded_filename: str) -> tuple[str, dict[str, Any]] | None:
    """
    Match an uploaded PDF filename against known form definitions.

    Checks whether any pdf stem (en or fr) from the definitions appears in the
    uploaded filename (case-insensitive).  For example, uploading a file named
    ``TAL_806A_E.pdf`` or ``my_TAL_806_E_copy.pdf`` will match the notice of
    rent increase form.

    Returns:
        (form_key, form_definition) tuple if matched, else None.
    """
    defs = _load_definitions()
    if not defs:
        return None

    name_lower = uploaded_filename.lower()
    # Strip extension for matching
    name_no_ext = name_lower.rsplit(".", 1)[0] if "." in name_lower else name_lower

    for form_key, form_def in defs.items():
        if form_key.startswith("_") or not isinstance(form_def, dict):
            continue  # skip schema metadata keys like _schema_version
        pdf_map = form_def.get("pdf", {})
        for lang, stem in pdf_map.items():
            if stem.lower() in name_no_ext:
                title_en = form_def.get("title", {}).get("en", form_key)
                print(f"[FormDefs] Matched '{uploaded_filename}' → {form_key} ({title_en})")
                return (form_key, form_def)

    return None


# ---------------------------------------------------------------------------
# Field description helpers
# ---------------------------------------------------------------------------

def _field_question(field_value: Any) -> str:
    """
    Extract the question string from a field value regardless of schema version.

    Schema v2: field_value is a dict with at least a ``question`` key.
    Schema v1 (legacy): field_value is a plain string.
    """
    if isinstance(field_value, dict):
        return field_value.get("question", "")
    return str(field_value)


def _section_fields(section: dict[str, Any]) -> dict[str, Any]:
    """
    Return a flat {pdf_field_name: field_value} dict for a section.

    Handles two layouts:
    - ``fields``-based sections (simple sections): returns section["fields"] directly.
    - ``options``-based sections (select_one sections): flattens all option fields
      into a single dict, preserving insertion order option-by-option.
    """
    if "fields" in section:
        return section["fields"]
    flat: dict[str, Any] = {}
    for _opt_key, opt in section.get("options", {}).items():
        flat.update(opt.get("fields", {}))
    return flat


def get_field_descriptions(
    form_def: dict[str, Any],
    role: str | None = None,
) -> dict[str, str]:
    """
    Build a flat {pdf_field_name: question} map for a given form + role.

    Supports both schema v1 (plain string values) and v2 (object values).
    If *role* is None, uses the first available field_set.
    """
    field_sets = form_def.get("field_sets", {})
    if not field_sets:
        return {}

    if role and role in field_sets:
        field_set = field_sets[role]
    else:
        # Use the first available field_set
        field_set = next(iter(field_sets.values()))

    flat: dict[str, str] = {}
    for _group_key, group in field_set.get("sections", {}).items():
        for field_name, field_value in _section_fields(group).items():
            flat[field_name] = _field_question(field_value)

    return flat


def get_all_field_names(form_def: dict[str, Any]) -> set[str]:
    """Return all known PDF field names across every field_set and group."""
    names: set[str] = set()
    for _role, field_set in form_def.get("field_sets", {}).items():
        for _group_key, group in field_set.get("sections", {}).items():
            names.update(_section_fields(group).keys())
    return names


# ---------------------------------------------------------------------------
# Group helpers (for group-by-group filling flow)
# ---------------------------------------------------------------------------

def get_group_order(
    form_def: dict[str, Any],
    role: str | None = None,
) -> list[str]:
    """
    Return the ordered list of group keys for a form definition.

    Preserves insertion order from the JSON (Python 3.7+ dict guarantee).
    """
    field_sets = form_def.get("field_sets", {})
    if not field_sets:
        return []

    if role and role in field_sets:
        field_set = field_sets[role]
    else:
        field_set = next(iter(field_sets.values()))

    return list(field_set.get("sections", {}).keys())


def get_group_info(
    form_def: dict[str, Any],
    group_key: str,
    role: str | None = None,
) -> dict[str, Any] | None:
    """
    Return a single group's definition dict (instruction, condition, fields).

    Returns None if the group_key is not found.
    """
    field_sets = form_def.get("field_sets", {})
    if not field_sets:
        return None

    if role and role in field_sets:
        field_set = field_sets[role]
    else:
        field_set = next(iter(field_sets.values()))

    return field_set.get("sections", {}).get(group_key)


def format_single_group_for_prompt(
    form_def: dict[str, Any],
    group_key: str,
    role: str | None = None,
) -> str:
    """
    Format a single group's field definitions for the agent system prompt.

    Returns a text block like::

        ### Current Group: Tenant Identification
        Instruction: Identify the tenant(s) …

        Fields to fill:
        - "Nom du locataire" → Full name of the lessee …
        - "Nom du locataire_2" → Second lessee name …

    Returns empty string if group_key is not found.
    """
    group = get_group_info(form_def, group_key, role)
    if not group:
        return ""

    group_title = group_key.replace("_", " ").title()
    parts: list[str] = [f"### Current Group: {group_title}"]

    instruction = group.get("instruction", "")
    if instruction:
        parts.append(f"Instruction: {instruction}")

    condition = group.get("condition", "")
    if condition:
        parts.append(f"⚠ Condition: {condition}")

    optional = group.get("optional", True)
    select_one = group.get("select_one", False)
    parts.append(f"Optional: {'yes' if optional else 'no'}")

    parts.append("")
    if select_one:
        parts.append("Select ONE option:")
        for opt_key, opt in group.get("options", {}).items():
            opt_label = opt.get("label", {}).get("en", opt_key.replace("_", " ").title())
            parts.append(f"  Option [{opt_key}]: {opt_label}")
            for field_name, field_value in opt.get("fields", {}).items():
                if isinstance(field_value, dict) and field_value.get("auto", False):
                    parts.append(f'    - "{field_name}" [checkbox, auto] → auto-checked when selected')
                    continue
                question = _field_question(field_value)
                if isinstance(field_value, dict):
                    ftype = field_value.get("type", "text")
                    fmt = field_value.get("format", "")
                    req = "required" if field_value.get("required", True) else "optional"
                    type_hint = f"[{ftype}{'/' + fmt if fmt else ''}, {req}]"
                else:
                    type_hint = "[text]"
                parts.append(f'    - "{field_name}" {type_hint} → {question}')
    else:
        parts.append("Fields to fill:")
        for field_name, field_value in group.get("fields", {}).items():
            question = _field_question(field_value)
            if isinstance(field_value, dict):
                ftype = field_value.get("type", "text")
                fmt = field_value.get("format", "")
                req = "required" if field_value.get("required", True) else "optional"
                type_hint = f"[{ftype}{'/' + fmt if fmt else ''}, {req}]"
            else:
                type_hint = "[text]"
            parts.append(f'  - "{field_name}" {type_hint} → {question}')

    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Prompt formatting
# ---------------------------------------------------------------------------

def get_form_catalog() -> list[dict[str, Any]]:
    """
    Return a catalog of all available forms for the frontend form selector.

    Each entry contains: key, title, pdf stems, section summaries, and total
    field count.  No LLM calls — pure JSON transformation.
    """
    defs = _load_definitions()
    catalog: list[dict[str, Any]] = []

    for form_key, form_def in defs.items():
        if form_key.startswith("_") or not isinstance(form_def, dict):
            continue

        title = form_def.get("title", {})
        pdf = form_def.get("pdf", {})
        meta = form_def.get("meta", {})

        # Build section summaries
        sections_summary: list[dict[str, Any]] = []
        total_fields = 0

        field_sets = form_def.get("field_sets", {})
        # Use the first field_set
        if field_sets:
            field_set = next(iter(field_sets.values()))
            for sec_key, sec in field_set.get("sections", {}).items():
                sec_fields = _section_fields(sec)
                field_count = len(sec_fields)
                total_fields += field_count
                sections_summary.append({
                    "key": sec_key,
                    "label": sec_key.replace("_", " ").title(),
                    "instruction": sec.get("instruction", ""),
                    "optional": sec.get("optional", True),
                    "select_one": sec.get("select_one", False),
                    "field_count": field_count,
                })

        catalog.append({
            "key": form_key,
            "title": title,
            "pdf": pdf,
            "meta": meta,
            "sections": sections_summary,
            "total_fields": total_fields,
        })

    return catalog


def get_form_by_key(form_key: str) -> dict[str, Any] | None:
    """Look up a form definition by its key. Returns None if not found."""
    defs = _load_definitions()
    val = defs.get(form_key)
    if isinstance(val, dict) and not form_key.startswith("_"):
        return val
    return None


def get_form_fields_structured(
    form_def: dict[str, Any],
    role: str | None = None,
) -> dict[str, Any]:
    """
    Return the full field structure for a form, organised by section.

    Used by the frontend sidebar to render fields grouped by section with
    labels, types, and required/optional info.
    """
    field_sets = form_def.get("field_sets", {})
    if not field_sets:
        return {"sections": {}}

    if role and role in field_sets:
        field_set = field_sets[role]
    else:
        field_set = next(iter(field_sets.values()))

    result_sections: dict[str, Any] = {}
    for sec_key, sec in field_set.get("sections", {}).items():
        sec_out: dict[str, Any] = {
            "label": sec_key.replace("_", " ").title(),
            "instruction": sec.get("instruction", ""),
            "optional": sec.get("optional", True),
            "select_one": sec.get("select_one", False),
        }
        if sec.get("select_one"):
            options_out: dict[str, Any] = {}
            for opt_key, opt in sec.get("options", {}).items():
                fields_out: dict[str, Any] = {}
                for fn, fv in opt.get("fields", {}).items():
                    if isinstance(fv, dict):
                        fields_out[fn] = {
                            "label": fv.get("label", {}),
                            "type": fv.get("type", "text"),
                            "required": fv.get("required", True),
                            "auto": fv.get("auto", False),
                        }
                    else:
                        fields_out[fn] = {"label": {}, "type": "text", "required": True}
                options_out[opt_key] = {
                    "label": opt.get("label", {}),
                    "fields": fields_out,
                }
            sec_out["options"] = options_out
        else:
            fields_out = {}
            for fn, fv in sec.get("fields", {}).items():
                if isinstance(fv, dict):
                    fields_out[fn] = {
                        "label": fv.get("label", {}),
                        "type": fv.get("type", "text"),
                        "required": fv.get("required", True),
                    }
                else:
                    fields_out[fn] = {"label": {}, "type": "text", "required": True}
            sec_out["fields"] = fields_out

        result_sections[sec_key] = sec_out

    return {"sections": result_sections}


# ---------------------------------------------------------------------------
# PDF template path resolver
# ---------------------------------------------------------------------------

_PDFS_DIR = Path(__file__).parent / "pdfs"


def get_pdf_template_path(form_key: str, lang: str = "en") -> Path | None:
    """
    Resolve the path to a pre-bundled blank PDF for a known form.

    Returns None if the form key is unknown or the PDF file does not exist.
    """
    form_def = get_form_by_key(form_key)
    if not form_def:
        return None

    stem = form_def.get("pdf", {}).get(lang)
    if not stem:
        # Fall back to any available language
        pdf_map = form_def.get("pdf", {})
        stem = next(iter(pdf_map.values()), None) if pdf_map else None
    if not stem:
        return None

    pdf_path = _PDFS_DIR / f"{stem}.pdf"
    return pdf_path if pdf_path.exists() else None


def format_definitions_for_prompt(
    form_def: dict[str, Any],
    role: str | None = None,
) -> str:
    """
    Format grouped field definitions as a readable text block for the agent
    system prompt.

    Example output::

        ## Known Form: Notice of rent increase (TAL_806)
        Role: fields_to_lessor — Fields to be filled by the lessor …

        ### Group: Tenant Identification
        Instruction: Identify the tenant(s) …

        Fields:
        - "Nom du locataire" → Full name of the lessee …
        - "Nom du locataire_2" → Second lessee name …

        ### Group: Rent Increase (Fixed Amount)
        Instruction: Specify the rent increase as a new fixed dollar amount.
        ⚠ Condition: Use ONLY if specifying the new rent as a fixed dollar
          amount.  Do NOT also fill the percentage-increase groups.

        Fields:
        - "Montant-1" → Current rent amount
        …
    """
    field_sets = form_def.get("field_sets", {})
    if not field_sets:
        return ""

    title_en = form_def.get("title", {}).get("en", "Unknown form")
    pdf_stems = form_def.get("pdf", {})
    pdf_label = " / ".join(pdf_stems.values()) if pdf_stems else ""

    parts: list[str] = [
        f"## Known Form: {title_en} ({pdf_label})",
        "",
    ]

    # Pick the field_set to render
    if role and role in field_sets:
        roles_to_render = {role: field_sets[role]}
    else:
        roles_to_render = field_sets

    for role_key, field_set in roles_to_render.items():
        set_desc = field_set.get("description", "")
        parts.append(f"**Role: {role_key}**" + (f" — {set_desc}" if set_desc else ""))
        parts.append("")

        for group_key, group in field_set.get("sections", {}).items():
            group_title = group_key.replace("_", " ").title()
            optional = group.get("optional", True)
            select_one = group.get("select_one", False)
            label = "select-one" if select_one else ("optional" if optional else "required")
            parts.append(f"### Group: {group_title} ({label})")

            instruction = group.get("instruction", "")
            if instruction:
                parts.append(f"Instruction: {instruction}")

            condition = group.get("condition", "")
            if condition:
                parts.append(f"⚠ Condition: {condition}")

            parts.append("")
            if select_one:
                parts.append("Select ONE option:")
                for opt_key, opt in group.get("options", {}).items():
                    opt_label = opt.get("label", {}).get("en", opt_key.replace("_", " ").title())
                    parts.append(f"  Option [{opt_key}]: {opt_label}")
                    for field_name, field_value in opt.get("fields", {}).items():
                        question = _field_question(field_value)
                        if isinstance(field_value, dict):
                            ftype = field_value.get("type", "text")
                            fmt = field_value.get("format", "")
                            req = "required" if field_value.get("required", True) else "optional"
                            type_hint = f"[{ftype}{'/' + fmt if fmt else ''}, {req}]"
                        else:
                            type_hint = "[text]"
                        parts.append(f'    - "{field_name}" {type_hint} → {question}')
            else:
                parts.append("Fields:")
                for field_name, field_value in group.get("fields", {}).items():
                    question = _field_question(field_value)
                    if isinstance(field_value, dict):
                        ftype = field_value.get("type", "text")
                        fmt = field_value.get("format", "")
                        req = "required" if field_value.get("required", True) else "optional"
                        type_hint = f"[{ftype}{'/' + fmt if fmt else ''}, {req}]"
                    else:
                        type_hint = "[text]"
                    parts.append(f'  - "{field_name}" {type_hint} → {question}')
            parts.append("")

    return "\n".join(parts)
