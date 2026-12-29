"""
usn_query.py - query the USN daily JSONL logs for file additions/deletions.
Read-only. No arguments -> today's summary; use filters to narrow.

Usage (python -I usn_query.py [options]):
  --date YYYY-MM-DD      which day (default today)
  --type create|delete|rename|all   event type (default create)
  --contains TEXT        name contains TEXT (substring, case-insensitive)
  --ext .py,.docx        only these extensions (comma separated)
  --exclude-noise        drop temp/cache/agent noise (default ON; --no-exclude to disable)
  --dedup                collapse repeated CREATE events for same name (default ON)
  --limit N              max rows to print (default 50)
  --db [PATH]            query the SQLite index (usn_index.py builds/updates it)
"""
import os, sys, json, glob, gzip, datetime, collections

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
DAILY = os.path.join(DISKCTL_HOME, 'usn', 'daily')
COLD = os.path.join(DISKCTL_HOME, 'usn', 'cold')
DB = os.path.join(DISKCTL_HOME, 'usn', 'usn_events.db')
NOISE = ('temp', 'cache', 'shadercache', 'crashpad', 'code cache', '.tmp', '~rf',
         'etilqs_', 'records.lock', '.quotas.json', 'owner-', 'chatcmpl-tool-',
         'stdout.log', 'node_modules', '.zcode', '.codex', '__pycache__',
         'prefetch', 'chrome', 'msedge', 'editor', 'extension', 'workspace storage',
         'crash', 'gpu', '.db-shm', '.db-wal', 'journal', 'manifest-', '.lock')

a = sys.argv[1:]
def opt(name, default=None):
    return a[a.index(name)+1] if name in a else default
date = opt('--date', datetime.date.today().strftime('%Y-%m-%d'))
etype = opt('--type', 'create')
contains = opt('--contains', '').lower()
exts = [x.strip().lower() for x in opt('--ext', '').split(',') if x.strip()]
exclude_noise = '--no-exclude' not in a
dedup = '--no-dedup' not in a
limit = int(opt('--limit', '50'))

def match_type(t):
    if etype == 'all': return True
    if etype == 'rename': return 'rename' in t
    return t == etype or t.startswith(etype + '+') or ('+' in t and etype in t.split('+'))


def load_jsonl():
    """Scan the day's daily/*.jsonl and cold/*.jsonl.gz (cold archival is transparent)."""
    rows = []
    sources = glob.glob(os.path.join(DAILY, date + '.jsonl')) + glob.glob(os.path.join(COLD, date + '.jsonl.gz'))
    for f in sources:
        stream = gzip.open(f, 'rt', encoding='utf-8') if f.endswith('.gz') else open(f, encoding='utf-8')
        with stream as fh:
            for line in fh:
                try: r = json.loads(line)
                except Exception: continue
                if not match_type(r.get('type','')): continue
                low = r.get('name','').lower()
                if contains and contains not in low: continue
                if exts and not any(low.endswith(e) for e in exts): continue
                if exclude_noise and any(n in low for n in NOISE): continue
                rows.append(r)
    return rows


def load_db(db):
    """Indexed path: date range and noise flag pushed into SQL (static, parameterized)."""
    import sqlite3
    if not os.path.exists(db):
        return None
    conn = sqlite3.connect(db, timeout=30)
    try:
        try:
            nxt = (datetime.datetime.strptime(date, '%Y-%m-%d') + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        except ValueError:
            nxt = date + '~'
        if exclude_noise:
            cur = conn.execute(
                'SELECT vol, ts, type, name, dir, usn, reason, frn, pfrn FROM events '
                'WHERE ts >= ? AND ts < ? AND noise = 0', (date, nxt))
        else:
            cur = conn.execute(
                'SELECT vol, ts, type, name, dir, usn, reason, frn, pfrn FROM events '
                'WHERE ts >= ? AND ts < ?', (date, nxt))
        rows = []
        for (vol, ts, typ, name, d, usn, reason, frn, pfrn) in cur:
            if not match_type(typ):
                continue
            low = name.lower()
            if contains and contains not in low:
                continue
            if exts and not any(low.endswith(e) for e in exts):
                continue
            rows.append({'vol': vol, 'ts': ts, 'type': typ, 'name': name, 'dir': bool(d),
                         'usn': usn, 'reason': reason, 'frn': frn, 'pfrn': pfrn})
        return rows
    finally:
        conn.close()


if '--db' in a:
    i = a.index('--db')
    dbpath = DB
    if i + 1 < len(a) and not a[i + 1].startswith('-'):
        dbpath = a[i + 1]
    rows = load_db(dbpath)
    if rows is None:
        print('db not found: %s (run usn_index.py --update first)' % dbpath)
        sys.exit(1)
else:
    rows = load_jsonl()

if dedup:
    seen = set(); uniq = []
    for r in rows:
        key = (r.get('vol'), r.get('name'), r.get('ts'))
        if key in seen: continue
        seen.add(key); uniq.append(r)
    rows = uniq

print('date=%s type=%s matched=%d (noise_excluded=%s dedup=%s)' % (date, etype, len(rows), exclude_noise, dedup))
for r in rows[:limit]:
    print('%s %s %-12s %s' % (r.get('ts',''), r.get('vol',''), r.get('type',''), r.get('name','')))
if len(rows) > limit:
    print('... %d more (use --limit N or --contains to narrow)' % (len(rows)-limit))
