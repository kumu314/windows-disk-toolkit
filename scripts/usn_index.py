"""
usn_index.py - incremental SQLite index over the USN daily/cold logs.

The daily JSONL logs are append-only text; querying one day means scanning
130 MB+ of lines (~12 s for 650k events). This builds an indexed SQLite copy
so the same query runs in milliseconds, and keeps it fresh incrementally by
remembering a byte offset per file.

Read-only on the logs. Writes only its own DB (and the .db-wal beside it).

Usage:
  python -I usn_index.py [--db PATH] [--update] [--stats] [--rebuild]
  --update    ingest new lines since the last run (cheap; what a query does first)
  --stats     print row counts per source
  --rebuild   drop and rebuild from scratch

Schema:
  events(src TEXT, vol TEXT, ts TEXT, type TEXT, name TEXT, dir INT,
         usn INT, reason TEXT, frn INT, pfrn INT)
  files(src TEXT PRIMARY KEY, bytes INT, offset INT, mtime REAL, complete INT)
Unique (src, usn) so re-ingesting a file after a rotation is idempotent.
"""
import os, sys, json, glob, gzip, sqlite3, time

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
BASE = os.path.join(DISKCTL_HOME, 'usn')
DAILY = os.path.join(BASE, 'daily')
COLD = os.path.join(BASE, 'cold')
DEFAULT_DB = os.path.join(BASE, 'usn_events.db')

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    src TEXT, vol TEXT, ts TEXT, type TEXT, name TEXT, dir INT,
    usn INT, reason TEXT, frn INT, pfrn INT, noise INT
);
CREATE TABLE IF NOT EXISTS files (
    src TEXT PRIMARY KEY, bytes INT, offset INT, mtime REAL, complete INT
);
"""

INDEXES = """
CREATE UNIQUE INDEX IF NOT EXISTS ux_events_src_usn ON events(src, usn);
CREATE INDEX IF NOT EXISTS ix_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS ix_events_name ON events(name);
CREATE INDEX IF NOT EXISTS ix_events_ts_noise ON events(ts, noise);
"""


NOISE = ('temp', 'cache', 'shadercache', 'crashpad', 'code cache', '.tmp', '~rf',
         'etilqs_', 'records.lock', '.quotas.json', 'owner-', 'chatcmpl-tool-',
         'stdout.log', 'node_modules', '.zcode', '.codex', '__pycache__',
         'prefetch', 'chrome', 'msedge', 'editor', 'extension', 'workspace storage',
         'crash', 'gpu', '.db-shm', '.db-wal', 'journal', 'manifest-', '.lock')


def _noise(name):
    low = (name or '').lower()
    return 1 if any(n in low for n in NOISE) else 0


def connect(db=DEFAULT_DB):
    os.makedirs(os.path.dirname(db), exist_ok=True)
    conn = sqlite3.connect(db, timeout=30)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.executescript(SCHEMA)
    # migrate an older DB that predates the noise column BEFORE creating the
    # index that references it (the index statement would fail otherwise).
    cols = [r[1] for r in conn.execute('PRAGMA table_info(events)')]
    if 'noise' not in cols:
        conn.execute('ALTER TABLE events ADD COLUMN noise INT DEFAULT 0')
        conn.commit()
    conn.executescript(INDEXES)
    return conn


def _row(r):
    return (r.get('src'), r.get('vol'), r.get('ts'), r.get('type'), r.get('name'),
            int(bool(r.get('dir'))), r.get('usn'), r.get('reason'),
            r.get('frn'), r.get('pfrn'), _noise(r.get('name')))


def ingest_jsonl(conn, path, src):
    """Append-only text: read from the saved byte offset, insert the new lines."""
    st = os.stat(path)
    row = conn.execute('SELECT offset, complete FROM files WHERE src=?', (src,)).fetchone()
    offset = row[0] if row else 0
    complete = row[1] if row else 0
    if complete:
        return 0
    if offset > st.st_size:          # file was replaced/rotated: start over
        offset = 0
    if st.st_size == offset:
        return 0
    n = 0
    with open(path, 'rb') as fh:
        fh.seek(offset)
        data = fh.read()
    for line in data.split(b'\n'):
        if not line.strip():
            continue
        try:
            r = json.loads(line.decode('utf-8', 'replace'))
        except Exception:
            continue
        if r.get('usn') is None:
            continue
        r['src'] = src
        cur = conn.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', _row(r))
        n += cur.rowcount
    # only advance past complete lines; a trailing partial line stays for next time
    last_nl = data.rfind(b'\n')
    consumed = offset + (last_nl + 1 if last_nl >= 0 else 0)
    conn.execute('INSERT INTO files(src,bytes,offset,mtime,complete) VALUES (?,?,?,?,?) '
                 'ON CONFLICT(src) DO UPDATE SET bytes=excluded.bytes, offset=excluded.offset, mtime=excluded.mtime',
                 (src, st.st_size, consumed, st.st_mtime, 0))
    return n


def ingest_gz(conn, path, src):
    """A cold .gz is closed and immutable: index it once, then never again."""
    row = conn.execute('SELECT complete FROM files WHERE src=?', (src,)).fetchone()
    if row and row[0]:
        return 0
    n = 0
    with gzip.open(path, 'rt', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get('usn') is None:
                continue
            r['src'] = src
            cur = conn.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?)', _row(r))
            n += cur.rowcount
    st = os.stat(path)
    conn.execute('INSERT INTO files(src,bytes,offset,mtime,complete) VALUES (?,?,?,?,?) '
                 'ON CONFLICT(src) DO UPDATE SET bytes=excluded.bytes, offset=excluded.offset, mtime=excluded.mtime, complete=excluded.complete',
                 (src, st.st_size, 0, st.st_mtime, 1))
    return n


def update(conn):
    """Ingest whatever is new. Returns (files_touched, rows_added).

    The index key is the DATE (YYYY-MM-DD), not the filename: a day's log
    moves from daily/<d>.jsonl to cold/<d>.jsonl.gz without changing its key,
    so cold archiving can never cause duplicate ingestion.
    """
    added = 0
    touched = 0
    for path in sorted(glob.glob(os.path.join(COLD, '*.jsonl.gz'))):
        day = os.path.basename(path).split('.')[0]
        row = conn.execute('SELECT complete FROM files WHERE src=?', (day,)).fetchone()
        if row and row[0]:
            continue
        n = ingest_gz(conn, path, day)
        if n:
            added += n; touched += 1
    for path in sorted(glob.glob(os.path.join(DAILY, '*.jsonl'))):
        day = os.path.basename(path).split('.')[0]
        row = conn.execute('SELECT complete FROM files WHERE src=?', (day,)).fetchone()
        if row and row[0]:
            continue
        n = ingest_jsonl(conn, path, day)
        if n:
            added += n; touched += 1
    conn.commit()
    return touched, added


def stats(conn):
    out = []
    for r in conn.execute('SELECT src, COUNT(*), MAX(ts) FROM events GROUP BY src ORDER BY src'):
        out.append(r)
    return out


def main():
    a = sys.argv[1:]
    def opt(name, default=None):
        return a[a.index(name) + 1] if name in a else default
    db = opt('--db', DEFAULT_DB)
    conn = connect(db)
    if '--rebuild' in a:
        conn.executescript('DROP TABLE IF EXISTS events; DROP TABLE IF EXISTS files;')
        conn.executescript(SCHEMA)
        conn.executescript(INDEXES)
    if '--update' in a or '--rebuild' in a:
        t0 = time.time()
        touched, added = update(conn)
        print('updated: files=%d rows_added=%d in %.2fs' % (touched, added, time.time() - t0))
    if '--stats' in a or '--rebuild' in a:
        for src, cnt, mx in stats(conn):
            print('  %-22s %8d rows  max_ts=%s' % (src, cnt, mx))
    conn.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
