"""Fixed local demonstration worker; accepts only the orchestrator's lane."""
import sys
from pathlib import Path

FILES = {'alpha': ('alpha.py', 'def double(value):\n    return value * 2\n'),
         'beta': ('beta.py', 'def increment(value):\n    return value + 1\n')}
if len(sys.argv) != 2 or sys.argv[1] not in FILES:
    raise SystemExit('invalid fixed lane')
name, content = FILES[sys.argv[1]]
Path(name).write_text(content, encoding='utf-8')
