"""
usn_roll.py - lifecycle helper for USN daily JSONL logs.

Two safe operations:
  1) NTFS-compress the daily directory in place (no deletion, files stay readable).
  2) Move day files older than --keep-days into an archive directory (no deletion).

Usage:
  python -I usn_roll.py [--dir DIR] [--archive DIR] [--keep-days 7] [--compact] [--apply] [--json]

Default is a dry-run report. --compact runs `compact /c /s:<dir>` (Windows built-in).
--apply moves old files to the archive; it never deletes them.
"""
import os, sys, json, time, subprocess, argparse

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
DEFAULT_DIR = os.path.join(DISKCTL_HOME, 'usn', 'daily')
DEFAULT_ARCHIVE = os.path.join(DISKCTL_HOME, 'usn', 'archive')


def inventory(directory):
    out = []
    if not os.path.isdir(directory):
        return out
    now = time.time()
    for name in sorted(os.listdir(directory)):
        p = os.path.join(directory, name)
        if not os.path.isfile(p) or not name.endswith('.jsonl'):
            continue
        st = os.stat(p)
        out.append({
            'name': name, 'path': p, 'bytes': st.st_size,
            'age_days': round((now - st.st_mtime) / 86400, 2),
        })
    return out


def compact(directory):
    if os.name != 'nt':
        return {'ok': False, 'reason': 'not windows'}
    # cmd avoids MSYS path conversion of /c and /s
    cmd = 'compact /c /s:%s' % os.path.abspath(directory)
    r = subprocess.run(['cmd', '/c', cmd], capture_output=True, text=True, encoding='gbk', errors='replace')
    return {'ok': r.returncode == 0, 'rc': r.returncode, 'tail': (r.stdout or '')[-600:]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--dir', default=DEFAULT_DIR)
    p.add_argument('--archive', default=DEFAULT_ARCHIVE)
    p.add_argument('--keep-days', type=float, default=7.0)
    p.add_argument('--compact', action='store_true', help='run NTFS compression in place')
    p.add_argument('--apply', action='store_true', help='move old files to archive (never deletes)')
    p.add_argument('--json', action='store_true')
    a = p.parse_args()

    files = inventory(a.dir)
    old = [f for f in files if f['age_days'] > a.keep_days]
    report = {
        'dir': a.dir, 'files': len(files), 'bytes': sum(f['bytes'] for f in files),
        'old_files': len(old), 'old_bytes': sum(f['bytes'] for f in old),
        'compact': None, 'moved': [],
    }
    if a.compact:
        report['compact'] = compact(a.dir)
    if a.apply and old:
        os.makedirs(a.archive, exist_ok=True)
        for f in old:
            dst = os.path.join(a.archive, f['name'])
            if os.path.exists(dst):
                dst = os.path.join(a.archive, f['name'] + '.dup')
            os.replace(f['path'], dst)  # move, never delete
            report['moved'].append({'from': f['path'], 'to': dst, 'bytes': f['bytes']})
    if a.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print('usn_roll dir=%s files=%d bytes=%d old=%d old_bytes=%d'
              % (a.dir, len(files), sum(f['bytes'] for f in files), len(old), sum(f['bytes'] for f in old)))
        if report['compact']:
            print('compact ok=%s rc=%s' % (report['compact']['ok'], report['compact'].get('rc')))
        print('mode=%s moved=%d' % ('APPLY' if a.apply else 'DRY-RUN', len(report['moved'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
