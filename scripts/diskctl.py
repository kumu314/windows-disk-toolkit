"""
diskctl.py - ONE entry point for the whole disk-space workflow.
It ORCHESTRATES existing, already-tested scripts; it does not reimplement them.
Read-only unless a subcommand explicitly says otherwise. Never deletes on its own.

Subcommands (each maps to an existing script):
  water                  disk headroom + RAM/pagefile            (scan_pagefile_ram.ps1)
  scan <root> [depth]    directory size tree -> JSON             (scan_dir.py)
  snap-diff <a> <b>      compare two scan_dir snapshots           (snap_diff.py)
  cache <root> [topN]    cache-class dirs -> JSON                (find_cache_dirs.py)
  usn [query opts]       query the daemon's daily log            (usn_query.py)
  usn-index [opts]       build/update the SQLite index           (usn_index.py)
  usn-roll [opts]        compress/archive USN daily logs         (usn_roll.py)
  usn-cold [opts]        lossless gzip cold archive for daily logs (usn_cold_archive.py)
  facts [opts]           derive facts index from USN logs        (facts_index.py)
  state [opts]           compact state digest from facts         (board_state.py)
  redline [--threshold GB --days N --min-mb MB --roots LIST]     (redline_pipeline.sh)
  gate <dir>             may-this-runtime-dir-be-deleted gates   (disposal_gate.py)
  exclusive --delete ..  pre-delete sha256 exclusive-byte audit  (exclusive_audit.py)
  admin                  destructive cleanup (needs admin+YES)   (cleanup_admin.ps1)

Usage:
  python -I diskctl.py <subcommand> [args...]
  python -I diskctl.py help

Design: this is a thin dispatcher. It uses this skill directory first and
optionally falls back to extra skill roots listed in DISKCTL_SKILL_ROOTS
(separated by os.pathsep).
"""
import os, sys, subprocess, glob

HERE = os.path.dirname(os.path.abspath(__file__))          # .../windows-disk-space-cleanup/scripts
SKILL = os.path.dirname(HERE)                              # .../windows-disk-space-cleanup
DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
SKILL_DIRS = [SKILL]
for extra in os.environ.get('DISKCTL_SKILL_ROOTS', '').split(os.pathsep):
    extra = extra.strip()
    if extra and os.path.isdir(extra) and extra not in SKILL_DIRS:
        SKILL_DIRS.append(extra)
SKILLS_ROOTS = []
for d in SKILL_DIRS:
    parent = os.path.dirname(d)
    if parent not in SKILLS_ROOTS:
        SKILLS_ROOTS.append(parent)

def find(script):
    for root in SKILL_DIRS:
        p = os.path.join(root, 'scripts', script)
        if os.path.exists(p):
            return p
    return None

def run_py(script, args):
    p = find(script)
    if not p:
        sys.exit('missing script: %s' % script)
    return subprocess.run([sys.executable, '-I', p] + args).returncode

def run_ps(script, args):
    p = find(script)
    if not p:
        sys.exit('missing script: %s' % script)
    return subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                           '-File', p] + args).returncode

def run_bash(script, args):
    p = find(script)
    if not p:
        sys.exit('missing script: %s' % script)
    return subprocess.run(['bash', p] + args).returncode

HELP = __doc__

def main():
    if len(sys.argv) < 2 or sys.argv[1] in ('help', '-h', '--help'):
        print(HELP); return 0
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == 'water':
        return run_ps('scan_pagefile_ram.ps1', rest)
    if cmd == 'scan':
        if not rest:
            sys.exit('usage: diskctl.py scan <root> [depth] [out.json]')
        root = rest[0]
        depth = rest[1] if len(rest) > 1 else '2'
        out = rest[2] if len(rest) > 2 else os.path.join(DISKCTL_HOME, 'scan.json')
        if len(rest) < 3:
            os.makedirs(DISKCTL_HOME, exist_ok=True)
        return run_py('scan_dir.py', [root, out, depth])
    if cmd == 'snap-diff':
        if len(rest) < 2:
            sys.exit('usage: diskctl.py snap-diff <before.json> <after.json> [--top N]')
        return run_py('snap_diff.py', rest)
    if cmd == 'cache':
        if not rest:
            sys.exit('usage: diskctl.py cache <root> [topN] [out.json]')
        root = rest[0]
        topn = rest[1] if len(rest) > 1 else '60'
        out = rest[2] if len(rest) > 2 else os.path.join(DISKCTL_HOME, 'cache.json')
        if len(rest) < 3:
            os.makedirs(DISKCTL_HOME, exist_ok=True)
        return run_py('find_cache_dirs.py', [root, out, topn])
    if cmd == 'usn':
        return run_py('usn_query.py', rest)
    if cmd == 'usn-index':
        return run_py('usn_index.py', rest)
    if cmd == 'usn-roll':
        return run_py('usn_roll.py', rest)
    if cmd == 'usn-cold':
        return run_py('usn_cold_archive.py', rest)
    if cmd == 'facts':
        return run_py('facts_index.py', rest)
    if cmd == 'state':
        return run_py('board_state.py', rest)
    if cmd == 'redline':
        def flag(name, default=''):
            return rest[rest.index(name) + 1] if name in rest else default
        if any(x.startswith('--') for x in rest):
            argv = [flag('--threshold', '20'), flag('--days', '3'), flag('--min-mb', '20'), flag('--roots', '')]
        else:
            argv = rest
        return run_bash('redline_pipeline.sh', argv)
    if cmd == 'gate':
        p = os.path.join(SKILLS_ROOTS[0], 'runtime-dir-disposal', 'scripts', 'disposal_gate.py')
        if not os.path.exists(p):
            for base in SKILLS_ROOTS[1:]:
                q = os.path.join(base, 'runtime-dir-disposal', 'scripts', 'disposal_gate.py')
                if os.path.exists(q): p = q; break
        if not os.path.exists(p):
            sys.exit('missing disposal_gate.py')
        return subprocess.run([sys.executable, p] + rest).returncode
    if cmd == 'exclusive':
        for base in SKILLS_ROOTS:
            q = os.path.join(base, 'pre-delete-exclusive-bytes-audit', 'scripts', 'exclusive_audit.py')
            if os.path.exists(q):
                return subprocess.run([sys.executable, '-I', q] + rest).returncode
        sys.exit('missing exclusive_audit.py')
    if cmd == 'admin':
        print('WARNING: cleanup_admin.ps1 is DESTRUCTIVE (clears recycle bins / WinSxS).')
        return run_ps('cleanup_admin.ps1', rest)
    print('unknown subcommand: %s\n' % cmd); print(HELP); return 2

if __name__ == '__main__':
    sys.exit(main())
