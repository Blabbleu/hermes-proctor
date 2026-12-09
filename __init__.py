"""Read a narrowly scoped, operator-provided Proctor sample receipt."""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

MAX_BYTES = 4096


class ReceiptError(Exception):
    """The receipt is absent, unreadable, or invalid."""


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def read_receipt(home):
    """Read one bounded regular file without following the receipt path's links."""
    if not all(hasattr(os, flag) for flag in ('O_NOFOLLOW', 'O_DIRECTORY', 'O_NONBLOCK')):
        raise ReceiptError('secure file access is unavailable on this platform')
    fds = []
    try:
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(os.fspath(home), directory_flags)
        fds.append(fd)
        for name in ('plugin-data', 'proctor'):
            fd = os.open(name, directory_flags, dir_fd=fd)
            fds.append(fd)
        fd = os.open('receipt.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        fds.append(fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise ValueError('not a bounded regular file')
        data = b''
        while len(data) <= MAX_BYTES:
            chunk = os.read(fd, MAX_BYTES + 1 - len(data))
            if not chunk:
                break
            data += chunk
        if len(data) > MAX_BYTES:
            raise ValueError('file too large')
        value = json.loads(data.decode('utf-8'), object_pairs_hook=_pairs)
        if (not isinstance(value, dict) or set(value) != {'schema', 'project', 'job_id', 'candidate_sha', 'check', 'passed'}
                or type(value['schema']) is not int or value['schema'] != 1
                or value['project'] != 'proctor-sample' or value['check'] != 'sample'
                or value['passed'] is not True
                or not isinstance(value['job_id'], str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', value['job_id'])
                or not isinstance(value['candidate_sha'], str)
                or not re.fullmatch(r'[0-9a-fA-F]{40}', value['candidate_sha'])):
            raise ValueError('invalid schema')
        return value
    except (OSError, ValueError, UnicodeError, TypeError, RecursionError) as exc:
        raise ReceiptError('receipt missing, unreadable, or invalid') from exc
    finally:
        for fd in reversed(fds):
            os.close(fd)


def demo():
    """Run the bundled worker and an independent check in disposable storage."""
    git = '/usr/bin/git'
    if not os.path.isfile(git) or not os.access(git, os.X_OK):
        raise RuntimeError('demo requires trusted Git at /usr/bin/git')
    bundle = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='hermes-proctor-') as temp:
        base = Path(temp)
        repo, hooks, template, home = (base / name for name in ('repo', 'hooks', 'template', 'home'))
        for directory in (repo, hooks, template, home):
            directory.mkdir(mode=0o700)
        # Deliberately replace, rather than filter, the inherited environment.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'XDG_CONFIG_HOME': str(home),
               'LC_ALL': 'C', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
               'GIT_CONFIG_SYSTEM': '/dev/null', 'GIT_ATTR_NOSYSTEM': '1',
               'GIT_TERMINAL_PROMPT': '0', 'GIT_CONFIG_COUNT': '0',
               'GIT_AUTHOR_NAME': 'Proctor Sample', 'GIT_AUTHOR_EMAIL': 'sample@localhost',
               'GIT_COMMITTER_NAME': 'Proctor Sample', 'GIT_COMMITTER_EMAIL': 'sample@localhost'}
        git_base = [git, '-c', 'core.hooksPath=' + str(hooks), '-c', 'commit.gpgSign=false',
                    '-c', 'core.fsmonitor=false', '--no-replace-objects']
        def run(command):
            return subprocess.run(command, cwd=repo, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=15).stdout
        try:
            run(git_base + ['init', '--quiet', '--template=' + str(template)])
            run([sys.executable, '-I', str(bundle / 'sample_worker.py')])
            run(git_base + ['add', '--', 'candidate.txt'])
            run(git_base + ['commit', '--quiet', '-m', 'Local sample candidate'])
            commit = run(git_base + ['rev-parse', '--verify', 'HEAD']).decode('ascii').strip()
            if not re.fullmatch(r'[0-9a-f]{40}', commit):
                raise ValueError('unexpected Git object format')
            check = run([sys.executable, '-I', str(bundle / 'sample_check.py'), git, commit, str(hooks)])
            if check != b'PASS: independent committed-content check\n':
                raise ValueError('unexpected check output')
        except (OSError, subprocess.SubprocessError, ValueError, UnicodeError) as exc:
            raise RuntimeError('local sample failed; no supervisor receipt was created') from exc
        print('LOCAL SAMPLE — not a supervisor receipt or an arbitrary-code sandbox')
        print('Candidate commit: ' + commit)
        print(check.decode('ascii').strip())
        print('Temporary repository removed after this command.')
        return commit


def swarm_demo():
    """Run two fixed workers in parallel, then check their combined commit."""
    from concurrent.futures import ThreadPoolExecutor

    git = '/usr/bin/git'
    if not os.path.isfile(git) or not os.access(git, os.X_OK):
        raise RuntimeError('swarm demo requires trusted Git at /usr/bin/git')
    bundle = Path(__file__).resolve().parent
    try:
        with tempfile.TemporaryDirectory(prefix='hermes-proctor-swarm-') as temp:
            base = Path(temp)
            repo, hooks, template, home = (base / n for n in ('repo', 'hooks', 'template', 'home'))
            for directory in (repo, hooks, template, home):
                directory.mkdir(mode=0o700)
            env = {'PATH': '/usr/bin:/bin', 'HOME': str(home), 'XDG_CONFIG_HOME': str(home),
                   'LC_ALL': 'C', 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null',
                   'GIT_CONFIG_SYSTEM': '/dev/null', 'GIT_ATTR_NOSYSTEM': '1',
                   'GIT_TERMINAL_PROMPT': '0', 'GIT_CONFIG_COUNT': '0',
                   'GIT_AUTHOR_NAME': 'Proctor Swarm', 'GIT_AUTHOR_EMAIL': 'swarm@localhost',
                   'GIT_COMMITTER_NAME': 'Proctor Swarm', 'GIT_COMMITTER_EMAIL': 'swarm@localhost',
                   'GIT_AUTHOR_DATE': '2000-01-01T00:00:00+0000',
                   'GIT_COMMITTER_DATE': '2000-01-01T00:00:00+0000'}
            git_base = [git, '-c', 'core.hooksPath=' + str(hooks), '-c', 'commit.gpgSign=false',
                        '-c', 'core.fsmonitor=false', '--no-replace-objects']
            def run(command, cwd=repo):
                return subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      check=True, timeout=15).stdout
            def g(*args, cwd=repo):
                return run(git_base + list(args), cwd)
            def sha(cwd):
                value = g('rev-parse', '--verify', 'HEAD', cwd=cwd).decode('ascii').strip()
                if not re.fullmatch(r'[0-9a-f]{40}', value):
                    raise ValueError('unexpected Git object format')
                return value
            g('init', '--quiet', '--template=' + str(template))
            g('commit', '--quiet', '--allow-empty', '-m', 'Swarm base')
            base_sha = sha(repo)
            lanes = ('alpha', 'beta')
            for lane in lanes:
                g('worktree', 'add', '--quiet', '--detach', str(base / lane), base_sha)
            def worker(lane):
                worktree = base / lane
                run([sys.executable, '-I', str(bundle / 'swarm_worker.py'), lane], worktree)
                g('add', '--', lane + '.py', cwd=worktree)
                g('commit', '--quiet', '-m', 'Worker ' + lane, cwd=worktree)
                result = sha(worktree)
                if g('diff-tree', '--no-commit-id', '--name-only', '-r', '-z', base_sha, result,
                     cwd=worktree) != (lane + '.py\0').encode('ascii'):
                    raise ValueError('worker modified unexpected paths')
                return result
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(worker, lane) for lane in lanes]
                commits = [future.result() for future in futures]
            # Apply only disjoint committed changes, in fixed lane order, to the base.
            for commit in commits:
                g('cherry-pick', '--quiet', commit)
            combined = sha(repo)
            check = run([sys.executable, '-I', str(bundle / 'swarm_check.py'), git, combined, str(hooks)])
            if check != b'PASS: independent combined-tree check\n':
                raise ValueError('unexpected check output')
    except (OSError, subprocess.SubprocessError, ValueError, UnicodeError) as exc:
        raise RuntimeError('local swarm demonstration failed; no result accepted') from exc
    print('LOCAL SWARM DEMONSTRATION — fixed local workers, not production AI workers')
    for lane, commit in zip(lanes, commits):
        print('Worker ' + lane + ' commit: ' + commit)
    print('Combined commit: ' + combined)
    print(check.decode('ascii').strip())
    print('Temporary worktrees and repository removed after this command.')
    return combined


def setup_cli(parser):
    sub = parser.add_subparsers(dest='proctor_action', required=True)
    sub.add_parser('status', help='Read the operator-provided sample receipt')
    sub.add_parser('demo', help='Run the fixed, disposable local sample')
    sub.add_parser('swarm-demo', help='Run the fixed local parallel swarm demonstration')


def run_cli(args):
    if args.proctor_action in ('demo', 'swarm-demo'):
        try:
            (demo if args.proctor_action == 'demo' else swarm_demo)()
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            raise SystemExit(1)
        return
    from hermes_cli.config import get_hermes_home
    show_status(get_hermes_home())


def show_status(home):
    try:
        receipt = read_receipt(home)
    except ReceiptError as exc:
        print('No valid supervisor sample receipt: ' + str(exc))
        raise SystemExit(1)
    print('Operator-provided supervisor sample receipt (not independently verified):')
    print(json.dumps(receipt, sort_keys=True))


def register(ctx):
    ctx.register_cli_command('proctor', 'Run the local sample or read a Proctor receipt', setup_cli, run_cli)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Proctor local sample and receipt viewer')
    parser.add_argument('action', choices=('demo', 'swarm-demo', 'status'))
    args = parser.parse_args()
    if args.action in ('demo', 'swarm-demo'):
        run_cli(argparse.Namespace(proctor_action=args.action))
    else:
        show_status(Path(os.environ.get('HERMES_HOME') or Path.home() / '.hermes'))
