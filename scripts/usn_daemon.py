"""
usn_daemon.py - continuously monitor NEW and DELETED files via NTFS USN journal.
Runs until the process is killed (logoff/shutdown); appends events to daily JSONL.
Must run elevated (fsutil usn readJournal needs admin). Read-only on monitored
filesystem; writes only its own state/log under $DISKCTL_HOME/usn/ (default ~/.diskctl/usn/).

Usage (normally launched by the scheduled task via usn_daemon_start.ps1):
  python -I usn_daemon.py [poll_seconds]
Default poll interval: 20 seconds.

USN reason bits tracked:
  FILE_CREATE 0x100, RENAME_NEW_NAME 0x2000 -> 'create'/'rename_new'
  FILE_DELETE 0x200, RENAME_OLD_NAME 0x1000 -> 'delete'/'rename_old'
"""
import os, sys, json, time, subprocess, csv, datetime

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
BASE_DIR = os.path.join(DISKCTL_HOME, 'usn')
DAILY = BASE_DIR + '/daily'
STATE = BASE_DIR + '/daemon_state.json'
POLL = int(sys.argv[1]) if len(sys.argv) > 1 else 20
VOLUMES = ('C', 'D')

BITS = [
    (0x00000100, 'create'),
    (0x00002000, 'rename_new'),
    (0x00000200, 'delete'),
    (0x00001000, 'rename_old'),
]

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding='gbk', errors='replace')

def parse_csv(text):
    rows = []
    for line in text.splitlines():
        line = line.strip()
        low = line.lower()
        if not line or low.startswith('usn,') or low.startswith('usn ') or \
           line.startswith('USN 日志') or line.startswith('第一个') or \
           line.startswith('下一个') or line.startswith('开始') or \
           line.startswith('最低') or line.startswith('最高'):
            continue
        try:
            parts = next(csv.reader([line]))
        except Exception:
            continue
        if len(parts) < 6:
            continue
        try:
            usn = int(parts[0].strip(), 0)
            reason = int(parts[3].strip(), 16) if parts[3].strip().lower().startswith('0x') else int(parts[3].strip(), 0)
            attr = parts[6].strip() if len(parts) > 6 else ''
        except ValueError:
            continue
        # 2026-12-21: record the NTFS FileReferenceNumber (and parent) so facts can be
        # resolved back to full paths later (fsutil file queryfilenamebyid / walk map).
        # The CSV carries them as 32-hex-digit ids; keep as int, absent -> None.
        frn = pfrn = None
        if len(parts) > 9:
            try: frn = int(parts[8].strip(), 16)
            except ValueError: pass
            try: pfrn = int(parts[9].strip(), 16)
            except ValueError: pass
        rows.append({
            'usn': usn, 'reason': reason,
            'is_dir': ('0x10' in attr.lower()) or (attr == '16'),
            'name': parts[1], 'time': normalize_ts(parts[5]),
            'frn': frn, 'pfrn': pfrn,
        })
    return rows

def normalize_ts(raw):
    """fsutil CSV timestamp is 'YYYY/MM/DD HH:MM:SS' (zh-CN) or 'YYYY-MM-DD HH:MM:SS'.
    Events carry the REAL event time, not the daemon write time."""
    s = (raw or '').strip().strip('"')
    if s:
        for fmt in ('%Y/%m/%d %H:%M:%S', '%Y-%m-%d %H:%M:%S'):
            try:
                return time.strftime('%Y-%m-%d %H:%M:%S', time.strptime(s, fmt))
            except ValueError:
                pass
    return time.strftime('%Y-%m-%d %H:%M:%S')

def classify(reason):
    return [label for bit, label in BITS if reason & bit]

def journal_bounds(vol):
    """Return (first_usn, next_usn) from queryjournal; (0, 0) on failure.

    2026-12-21: when the daemon has been down long enough for the journal to roll,
    the stored start USN falls before '第一个 Usn' and readJournal exits rc=1.
    The caller clamps to first_usn (oldest retained record) instead of dying.
    """
    out = run(['fsutil', 'usn', 'queryjournal', vol + ':']).stdout
    first = nxt = 0
    for line in out.splitlines():
        try:
            if '第一个 Usn' in line or 'First Usn' in line:
                first = int(line.split(':')[-1].strip(), 16)
            elif '下一个 Usn' in line or 'Next Usn' in line:
                nxt = int(line.split(':')[-1].strip(), 16)
        except ValueError:
            pass
    return first, nxt

def current_usn(vol):
    return journal_bounds(vol)[1]

def load_state():
    if os.path.exists(STATE):
        try:
            return json.load(open(STATE, encoding='utf-8'))
        except Exception:
            pass
    return {vol: current_usn(vol) for vol in VOLUMES}

def save_state(state):
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE)

def day_file():
    d = datetime.date.today().strftime('%Y-%m-%d')
    return os.path.join(DAILY, d + '.jsonl')

def main():
    os.makedirs(DAILY, exist_ok=True)
    state = load_state()
    log = open(BASE_DIR + '/daemon.log', 'a', encoding='utf-8')
    def note(msg):
        log.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + msg + '\n')
        log.flush()
    note('DAEMON START poll=%ss state=%s' % (POLL, state))
    try:
        while True:
            for vol in VOLUMES:
                start = state.get(vol, 0)
                first, nxt = journal_bounds(vol)
                if first and (start == 0 or start < first):
                    note('%s journal rolled: start %d < first %d, clamp to first (gap unrecoverable)' % (vol, start, first))
                    start = first
                    state[vol] = start
                r = run(['fsutil', 'usn', 'readJournal', vol + ':', 'startUsn=%d' % start, 'csv'])
                if r.returncode != 0:
                    # Race: journal may roll between query and read. Re-query and retry once.
                    first, nxt = journal_bounds(vol)
                    if first and start < first:
                        start = first
                        r = run(['fsutil', 'usn', 'readJournal', vol + ':', 'startUsn=%d' % start, 'csv'])
                if r.returncode != 0:
                    note('%s readJournal ERROR rc=%d %s (first=%d next=%d)' % (vol, r.returncode, r.stderr[:120], first, nxt))
                    # Do NOT advance the checkpoint on failure: jumping to nxt
                    # skips the whole unread range and loses events silently.
                    continue
                rows = parse_csv(r.stdout)
                events = []
                max_usn = start
                for row in rows:
                    max_usn = max(max_usn, row['usn'])
                    if row['usn'] <= start:
                        continue
                    kinds = classify(row['reason'])
                    if not kinds:
                        continue
                    events.append({
                        'ts': row.get('time') or time.strftime('%Y-%m-%d %H:%M:%S'),
                        'vol': vol, 'type': '+'.join(kinds),
                        'name': row['name'], 'dir': row['is_dir'],
                        'usn': row['usn'], 'reason': hex(row['reason']),
                        'frn': row.get('frn'), 'pfrn': row.get('pfrn'),
                    })
                if events:
                    with open(day_file(), 'a', encoding='utf-8') as f:
                        for e in events:
                            f.write(json.dumps(e, ensure_ascii=False) + '\n')
                        f.flush()
                    note('%s wrote %d events (usn %d -> %d)' % (vol, len(events), start, max_usn))
                state[vol] = max_usn
                save_state(state)
            time.sleep(POLL)
    except KeyboardInterrupt:
        note('DAEMON STOP (KeyboardInterrupt)')
    finally:
        log.close()

if __name__ == '__main__':
    main()
