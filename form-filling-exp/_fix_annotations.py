"""Add `from __future__ import annotations` to all backend files for Python 3.9 compat."""
import sys

files = [
    'backend/pdf_processor.py',
    'backend/agent.py',
    'backend/llm.py',
    'backend/main.py',
    'backend/parser.py',
]

for fpath in files:
    with open(fpath, 'r') as f:
        content = f.read()

    if 'from __future__ import annotations' in content:
        print(f'Already OK: {fpath}')
        continue

    # Insert after module docstring if present, otherwise at the very top
    if content.startswith('"""'):
        end = content.find('"""', 3)
        if end != -1:
            insert_pos = end + 3
            if insert_pos < len(content) and content[insert_pos] == '\n':
                insert_pos += 1
            content = content[:insert_pos] + 'from __future__ import annotations\n\n' + content[insert_pos:]
        else:
            content = 'from __future__ import annotations\n\n' + content
    elif content.startswith("'''"):
        end = content.find("'''", 3)
        if end != -1:
            insert_pos = end + 3
            if insert_pos < len(content) and content[insert_pos] == '\n':
                insert_pos += 1
            content = content[:insert_pos] + 'from __future__ import annotations\n\n' + content[insert_pos:]
        else:
            content = 'from __future__ import annotations\n\n' + content
    else:
        content = 'from __future__ import annotations\n\n' + content

    with open(fpath, 'w') as f:
        f.write(content)
    print(f'Updated: {fpath}')

print('Done.')
