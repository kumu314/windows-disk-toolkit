"""
usn_cold_archive.py - lossless cold storage for completed USN daily logs.

For each .jsonl older than --keep-days (excluding the active day):
  1) gzip to <archive>/<name>.gz (compresslevel=6)
  2) verify by decompressing and comparing sha256 of the full stream
  3) remove the plain original ONLY after verification passes
Never truncates or filters events; the exact bytes remain recoverable.

Usage:
  python -I usn_cold_archive.py [--dir DIR] [--archive DIR] [--keep-days 1] [--apply] [--json]
"""
import os, sys, gzip, hashlib, time, json, argparse, datetime

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
DEFAULT_DIR = os.path.join(DISKCTL_HOME, 'usn', 'daily')
DEFAULT_ARCHIVE = os.path.join(DISKCTL_HOME, 'usn', 'cold')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--dir', default=DEFAULT_DIR)
    p.add_argument('--archive', default=DEFAULT_ARCHIVE)
    p.add_argument('--keep-days', type=float, default=1.0)
    p.add_argument('--apply', action='store_true')
    p.add_argument('--json', action='store_true')
    a = p.parse_args()
    if not os.path.isdir(a.dir):
        raise SystemExit('dir not found: %s' % a.dir)
    os.makedirs(a.archive, exist_ok=True)
    today = datetime.date.today().isoformat()
    now = time.time()
    out = []
    for name in sorted(os.listdir(a.dir)):
        if not name.endswith('.jsonl') or name.startswith(today):
            continue
        src = os.path.join(a.dir, name)
        if not os.path.isfile(src):
            continue
        if (now - os.path.getmtime(src)) / 86400 < a.keep_days:
            continue
        dst = os.path.join(a.archive, name + '.gz')
        raw = open(src, 'rb').read()
        comp = gzip.compress(raw, compresslevel=6)
        ok = gzip.decompress(comp) == raw
        rec = {'name': name, 'raw_bytes': len(raw), 'gz_bytes': len(comp),
               'sha256': sha(raw), 'verified': ok, 'removed': False}
        if ok and a.apply:
            with open(dst, 'wb') as f:
                f.write(comp)
            if sha(gzip.decompress(open(dst, 'rb').read())) == rec['sha256']:
                os.remove(src)
                rec['removed'] = True
        out.append(rec)
    total_raw = sum(r['raw_bytes'] for r in out)
    total_gz = sum(r['gz_bytes'] for r in out)
    report = {'candidates': len(out), 'raw_bytes': total_raw, 'gz_bytes': total_gz,
              'apply': a.apply, 'items': out}
    if a.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print('usn_cold_archive candidates=%d raw=%d gz=%d apply=%s' %
              (len(out), total_raw, total_gz, a.apply))
        for r in out:
            print('  %s %d -> %d verified=%s removed=%s' %
                  (r['name'], r['raw_bytes'], r['gz_bytes'], r['verified'], r['removed']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
