"""
board_state.py - render a compact (<=200 token) state digest from a facts index.

Read-only. Reads the JSONL written by facts_index.py and prints a digest grouped
by the first path segment under a chosen base directory.

Usage:
  python -I board_state.py [facts.jsonl] [--base DIR] [--json] [--groups N]

Default base: $DISKCTL_BASE, else the current working directory.
Default facts path: $DISKCTL_HOME/usn/facts.jsonl (DISKCTL_HOME defaults to ~/.diskctl).

Output example:
  board state  facts=15  changed=3  base=project
  src             10 files    28 KB  chg  2  last 23:47
  docs             3 files     2 KB  chg  1  last 00:13
  tests            2 files     9 KB  chg  0  last -
"""
import os, sys, json, collections

args = sys.argv[1:]
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
DEFAULT_PATH = os.path.join(DISKCTL_HOME, 'usn', 'facts.jsonl')
PATH = next((a for a in args if not a.startswith('--')), DEFAULT_PATH)
BASE = opt('--base', os.environ.get('DISKCTL_BASE', os.getcwd()))
AS_JSON = '--json' in args
MAX_GROUPS = int(opt('--groups', '6'))

def norm(p):
    return p.replace(chr(92), '/').rstrip('/')

def group_of(p):
    q = norm(p)
    b = norm(os.path.abspath(BASE))
    if q == b:
        return '.'
    if q.startswith(b + '/'):
        rest = q[len(b) + 1:]
        return rest.split('/')[0] or '.'
    return 'other'

def main():
    if not os.path.exists(PATH):
        sys.exit('no facts index at %s (run facts_index.py first)' % PATH)
    facts = []
    with open(PATH, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                facts.append(json.loads(line))
            except Exception:
                pass
    agg = collections.defaultdict(lambda: {'n': 0, 'b': 0, 'last': '', 'chg': 0, 'gone': 0})
    for r in facts:
        g = group_of(r.get('path', ''))
        a = agg[g]
        a['n'] += 1
        a['b'] += int(r.get('size') or 0)
        if r.get('gone'):
            a['gone'] += 1
        ts = str(r.get('ts') or '')
        if ts:
            a['chg'] += 1
        if ts > a['last']:
            a['last'] = ts
    rows = sorted(agg.items(), key=lambda kv: -kv[1]['n'])[:MAX_GROUPS]
    if AS_JSON:
        print(json.dumps({'facts': len(facts), 'changed': sum(v['chg'] for _, v in rows), 'base': os.path.abspath(BASE),
                          'groups': [{'group': g, 'files': v['n'], 'bytes': v['b'], 'changed': v['chg'], 'gone': v['gone'], 'last': v['last']}
                                     for g, v in rows]}, ensure_ascii=False))
        return
    print('board state  facts=%d  changed=%d  base=%s' % (len(facts), sum(v['chg'] for _, v in rows), os.path.basename(os.path.abspath(BASE))))
    for g, v in rows:
        hhmm = v['last'][11:16] if len(v['last']) >= 16 else '-'
        kb = max(1, v['b'] // 1024)
        print('%-14s %5d files %7d KB  chg %2d gone %2d  last %s' % (g, v['n'], kb, v['chg'], v['gone'], hhmm))

if __name__ == '__main__':
    main()
