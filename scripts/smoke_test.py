"""
smoke_test.py - self-contained runtime smoke test for the USN index/query/diff.

Runs entirely inside a temporary DISKCTL_HOME (no touching the real state):
  1) write a synthetic daily JSONL (incl. noise names and a duplicate usn)
  2) usn_index --update            -> rows land in SQLite
  3) usn_query --db               -> same count as the JSONL path
  4) cold archive the day (.gz)    -> usn_query still answers, no duplicates
  5) snap_diff two snapshots       -> reports the delta

Exit code 0 on success, 1 on the first failed assertion.
"""
import json, os, shutil, subprocess, sys, tempfile, gzip, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def run(args, env, expect=0):
    script = os.path.join(HERE, args[0])
    p = subprocess.run([PY, '-I', script] + args[1:], capture_output=True, text=True, env=env)
    if p.returncode != expect:
        print('FAILED:', args)
        print(p.stdout[-1500:])
        print(p.stderr[-1500:])
        raise SystemExit(1)
    return p.stdout


def main():
    base = tempfile.mkdtemp(prefix='diskctl-smoke-')
    env = dict(os.environ)
    env['DISKCTL_HOME'] = base
    usn = os.path.join(base, 'usn')
    daily = os.path.join(usn, 'daily')
    cold = os.path.join(usn, 'cold')
    os.makedirs(daily, exist_ok=True)
    os.makedirs(cold, exist_ok=True)

    # --- 1) synthetic day log ---
    day = '2026-01-02'
    events = [
        {'ts': day + ' 10:00:00', 'vol': 'C', 'type': 'create', 'name': 'report.docx',
         'dir': False, 'usn': 100, 'reason': '0x100', 'frn': 1, 'pfrn': 2},
        {'ts': day + ' 10:00:01', 'vol': 'C', 'type': 'create', 'name': 'notes.txt',
         'dir': False, 'usn': 101, 'reason': '0x100', 'frn': 3, 'pfrn': 4},
        {'ts': day + ' 10:00:02', 'vol': 'C', 'type': 'create', 'name': 'Temp\\junk.tmp',
         'dir': False, 'usn': 102, 'reason': '0x100', 'frn': 5, 'pfrn': 6},
        {'ts': day + ' 10:00:03', 'vol': 'D', 'type': 'delete', 'name': 'old.bin',
         'dir': False, 'usn': 103, 'reason': '0x200', 'frn': 7, 'pfrn': 8},
        # duplicate usn -> INSERT OR IGNORE must keep one
        {'ts': day + ' 10:00:00', 'vol': 'C', 'type': 'create', 'name': 'report.docx',
         'dir': False, 'usn': 100, 'reason': '0x100', 'frn': 1, 'pfrn': 2},
    ]
    src = os.path.join(daily, day + '.jsonl')
    with open(src, 'w', encoding='utf-8') as f:
        for e in events:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')

    # --- 2) build index ---
    out = run(['usn_index.py', '--update', '--stats'], env)
    print(out.strip())
    if 'rows_added=4' not in out:
        print('EXPECTED rows_added=4 (4 unique usn)')
        raise SystemExit(1)

    # --- 3) query: db path vs jsonl path must agree ---
    j = run(['usn_query.py', '--date', day, '--type', 'create', '--limit', '50'], env)
    d = run(['usn_query.py', '--date', day, '--type', 'create', '--limit', '50', '--db'], env)
    n_jsonl = int(j.split('matched=')[1].split()[0])
    n_db = int(d.split('matched=')[1].split()[0])
    print('jsonl matched=%d  db matched=%d' % (n_jsonl, n_db))
    if n_jsonl != n_db or n_jsonl != 2:
        print('EXPECTED both = 2 (report.docx + notes.txt; junk.tmp filtered as noise)')
        raise SystemExit(1)

    # --- 4) cold-archive the day, query must still answer and not duplicate ---
    gz = os.path.join(cold, day + '.jsonl.gz')
    with open(src, 'rb') as fi, gzip.open(gz, 'wb') as fo:
        fo.write(fi.read())
    os.remove(src)
    run(['usn_index.py', '--update'], env)
    c = sqlite3.connect(os.path.join(usn, 'usn_events.db'))
    n_after = c.execute('SELECT COUNT(*) FROM events').fetchone()[0]
    c.close()
    print('rows after cold archive =', n_after)
    if n_after != 4:
        print('EXPECTED still 4 (date-keyed src must not re-ingest the cold copy)')
        raise SystemExit(1)
    d2 = run(['usn_query.py', '--date', day, '--type', 'create', '--limit', '50', '--db'], env)
    n_db2 = int(d2.split('matched=')[1].split()[0])
    if n_db2 != 2:
        print('EXPECTED db still answers 2 after the day moved to cold/')
        raise SystemExit(1)
    j2 = run(['usn_query.py', '--date', day, '--type', 'create', '--limit', '50'], env)
    n_j2 = int(j2.split('matched=')[1].split()[0])
    if n_j2 != 2:
        print('EXPECTED jsonl path still answers 2 from cold/*.gz')
        raise SystemExit(1)

    # --- 5) snap_diff ---
    def snap(name, appdata_gb, desktop_gb):
        p = os.path.join(base, name)
        data = {'root': 'X:/', 'taken_at': '2026-01-01 00:00:00 +0000',
                'total_bytes': int((appdata_gb + desktop_gb) * 2**30),
                'children': [
                    {'name': 'AppData', 'gb': appdata_gb, 'bytes': int(appdata_gb * 2**30)},
                    {'name': 'Desktop', 'gb': desktop_gb, 'bytes': int(desktop_gb * 2**30)},
                ]}
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        return p

    a = snap('before.json', 10.0, 2.0)
    b = snap('after.json', 11.5, 2.0)
    o = run(['diskctl.py', 'snap-diff', a, b, '--top', '1'], env)
    print(o.strip())
    if '+1.50GB' not in o or 'AppData' not in o:
        print('EXPECTED +1.50GB on AppData')
        raise SystemExit(1)

    # Exercise the public entry point from an entirely fresh DISKCTL_HOME.
    tree = os.path.join(base, 'sample')
    deep = os.path.join(tree, 'app', 'pkg')
    os.makedirs(deep)
    with open(os.path.join(deep, 'input.txt'), 'wb') as f:
        f.write(b'1234')
    fresh = dict(env, DISKCTL_HOME=os.path.join(base, 'new-state'))
    for depth in (0, 1, 2):
        run(['diskctl.py', 'scan', tree, str(depth)], fresh)
        with open(os.path.join(fresh['DISKCTL_HOME'], 'scan.json'), encoding='utf-8') as f:
            data = json.load(f)
        assert data['total_bytes'] == 4 and data['files'] == 1
        assert (len(data['children']) == 1) == (depth >= 1)
        if depth >= 1:
            assert data['children'][0]['name'] == 'app'
            assert (data['children'][0].get('children', []) != []) == (depth == 2)
        if depth == 2:
            assert data['children'][0]['children'][0]['name'] == 'pkg'
    run(['diskctl.py', 'scan', os.path.join(base, 'absent')], fresh, expect=1)
    print('dispatcher, fresh state and scan depths 0/1/2 OK')
    shutil.rmtree(base, ignore_errors=True)
    print('SMOKE OK')


if __name__ == '__main__':
    main()
