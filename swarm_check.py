"""Independent fixed check of the entire committed combined Git tree."""
import re
import subprocess
import sys

if len(sys.argv) != 4 or sys.argv[1] != '/usr/bin/git' or not re.fullmatch(r'[0-9a-f]{40}', sys.argv[2]):
    raise SystemExit('invalid check invocation')
git, sha, hooks = sys.argv[1:]
base = [git, '-c', 'core.hooksPath=' + hooks, '-c', 'core.fsmonitor=false', '--no-replace-objects']
def run(*args):
    return subprocess.run(base + list(args), check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=15).stdout
expected = b'100644 blob '
entries = run('ls-tree', '-r', '-z', '--full-tree', sha).split(b'\0')
if len(entries) != 3 or entries[-1] != b'':
    raise SystemExit('unexpected tree')
for entry, name, content in zip(entries[:2], (b'alpha.py', b'beta.py'),
                                (b'def double(value):\n    return value * 2\n',
                                 b'def increment(value):\n    return value + 1\n')):
    prefix = expected + b'[0-9a-f]{40}\t' + re.escape(name)
    if not re.fullmatch(prefix, entry):
        raise SystemExit('unexpected tree entry')
    if run('show', sha + ':' + name.decode('ascii')) != content:
        raise SystemExit('unexpected content')
print('PASS: independent combined-tree check')
