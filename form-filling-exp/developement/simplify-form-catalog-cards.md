# Simplify Form Catalog Cards

> **Date:** March 3, 2026  
> **File:** `web/src/components/FormCatalog.tsx`

## Request

> "Don't show this here and just have the name of the form and the toggle. Also add the form as dummy 2 below it."

The form catalog cards were showing too much detail (section list, field counts, version). User wanted:
1. **Simplify each card** — show only the form name + EN/FR language toggle + Select button
2. **Add 2 dummy cards** below the real form as placeholders for future forms

## Changes

### Removed from FormCard
- Section preview list (numbered sections with field counts and optional badges)
- "5 sections · 21 fields" subtitle
- "Version 2025" text

### FormCard now shows
- Form name (respects EN/FR toggle)
- EN / FR toggle buttons
- "Select Form" button

### Added DummyFormCard component
- Reusable component accepting a `title` prop
- Rendered at 60% opacity
- EN/FR badges (non-interactive, greyed out)
- Disabled "Coming Soon" button

### Two dummy entries added
1. "Application for lease fixation"
2. "Notice of non-renewal of lease"
