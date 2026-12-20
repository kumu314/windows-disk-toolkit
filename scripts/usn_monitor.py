"""
usn_monitor.py - read NTFS USN journal increments since a baseline (via fsutil).
Read-only on the filesystem; writes only its own report and advances the checkpoint
under $DISKCTL_HOME/usn/ (default ~/.diskctl/usn/). No daemon, no file modification.

Usage:
  python -I usn_monitor.py <baseline.json> [output.json]
  - baseline.json: {"created_at":..., "volumes":{"C":{"next_usn":...,"journal_id":...}, ...}}
  - Reads new entries via `fsutil usn readJournal <vol>: startUsn=<usn> csv`, filters to
    CREATE / RENAME_NEW_NAME, prints summary, writes report, advances checkpoint.
  - Run elevated once if fsutil denies access; no admin needed for normal fsutil query.
"""
import os, sys, json, time, subprocess, csv, io

BASE = sys.argv[1]
DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(DISKCTL_HOME, 'usn', 'latest.json')
CREATE_REASONS = {0x00000100, 0x00002000}  # FILE_CREATE, RENAME_NEW_NAME

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, encoding='gbk', errors='replace')

def parse_csv(text):
    # fsutil csv header (zh-CN): Usn,文件名,文件名长度,原因编号,原因,时间戳,文件属性编号,文件属性,文件ID,父文件ID,...
    # Some locales use English: Usn,FileName,FileNameLength,Reason,ReasonText,...
    rows = []
    for line in text.splitlines():
        line = line.strip()
        low = line.lower()
        if not line or low.startswith('usn,') or low.startswith('usn ') or line.startswith('USN 日志') or line.startswith('第一个') or line.startswith('下一个') or line.startswith('开始') or line.startswith('最低') or line.startswith('最高'):
            continue
        parts = None
        try:
            parts = next(csv.reader([line]))
        except Exception:
            continue
        if len(parts) < 6:
            continue
        try:
            usn = int(parts[0].strip(), 0)
            # reason code is column 3 (原因编号) in zh-CN header above
            reason = int(parts[3].strip(), 16) if parts[3].strip().lower().startswith('0x') else int(parts[3].strip(), 0)
            attr = parts[6].strip() if len(parts) > 6 else ''
        except ValueError:
            continue
        is_dir = ('0x10' in attr.lower()) or (attr == '16')
        # name may be quoted with commas; csv.reader already split correctly -> column 1
        name = parts[1]
        rows.append({
            'usn': usn, 'reason': reason, 'is_dir': is_dir,
            'name': name, 'time': parts[5],
        })
    return rows

def main():
    baseline = json.load(open(BASE, encoding='utf-8'))
    result = {'read_at': time.strftime('%Y-%m-%d %H:%M:%S %z'), 'volumes': {}}
    total = 0
    for vol, meta in baseline['volumes'].items():
        start = meta['next_usn']
        r = run(['fsutil', 'usn', 'readJournal', vol + ':', 'startUsn=%d' % start, 'csv'])
        if r.returncode != 0:
            result['volumes'][vol] = {'error': 'fsutil rc=%d %s' % (r.returncode, r.stderr[:200])}
            print(vol, 'ERROR', r.stderr[:200])
            continue
        all_rows = parse_csv(r.stdout)
        new = [x for x in all_rows if x['usn'] > start and (x['reason'] & 0x00002100)]
        # advance checkpoint to max USN seen (or keep start if none)
        max_usn = max([x['usn'] for x in all_rows], default=start)
        next_usn = max(max_usn, start)
        result['volumes'][vol] = {
            'start_usn': start, 'next_usn': next_usn,
            'new_entries': len(new), 'events': new,
        }
        meta['next_usn'] = next_usn
        total += len(new)
        print('%s: %d new entries (usn %d -> %d)' % (vol, len(new), start, next_usn))
        for e in new[:20]:
            print('   %s %s %s' % (e['time'], '[DIR]' if e['is_dir'] else '     ', e['name']))
    json.dump(result, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    with open(BASE, 'w', encoding='utf-8') as f:
        json.dump(baseline, f, ensure_ascii=False, indent=2)
    print('new entries total:', total, '| report:', OUT)

if __name__ == '__main__':
    main()
