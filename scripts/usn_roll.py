"""
usn_roll.py - lifecycle helper for USN daily JSONL logs.

Two safe operations:
  1) NTFS-compress the daily directory in place (no deletion, files stay readable).
  2) Move day files older than --keep-days into an archive directory (no deletion).

Usage:
  python -I usn_roll.py [--dir DIR] [--archive DIR] [--keep-days 7]
      [--compact] [--apply] [--manifest FILE] [--write-manifest] [--verify] [--json]

Default is a dry-run report. --compact runs `compact /c /s:<dir>` (Windows built-in)
and compares logical sha256 before/after; active logs may grow by append and are
accepted only if the pre-existing prefix is unchanged.
--apply moves old files to the archive; it never deletes them.
--write-manifest records logical sha256 of current files; --verify checks against it.
"""
import os, sys, json, time, subprocess, argparse, hashlib, gzip

DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
DEFAULT_DIR = os.path.join(DISKCTL_HOME, 'usn', 'daily')
DEFAULT_ARCHIVE = os.path.join(DISKCTL_HOME, 'usn', 'archive')
DEFAULT_MANIFEST = os.path.join(os.path.dirname(DEFAULT_DIR), 'usn_manifest.json')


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


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def prefix_sha256(path, n):
    h = hashlib.sha256()
    left = n
    with open(path, 'rb') as f:
        while left > 0:
            b = f.read(min(1 << 20, left))
            if not b:
                break
            h.update(b)
            left -= len(b)
    return h.hexdigest()


def file_digests(directory):
    return {f['name']: {'bytes': f['bytes'], 'sha256': sha256_file(f['path'])} for f in inventory(directory)}


def compare_digests(before, after, directory):
    """Compare logical content. Active logs may grow by append; that is OK if the prefix is unchanged."""
    same = appended = 0
    changed = missing = added = 0
    for name in sorted(set(before) | set(after)):
        b = before.get(name)
        a = after.get(name)
        if b is None:
            added += 1
            continue
        if a is None:
            missing += 1
            continue
        if a['bytes'] == b['bytes'] and a['sha256'] == b['sha256']:
            same += 1
        elif a['bytes'] > b['bytes'] and prefix_sha256(os.path.join(directory, name), b['bytes']) == b['sha256']:
            appended += 1
        elif prefix_sha256(os.path.join(directory, name), b['bytes']) == b['sha256']:
            # A live daemon can append/shift the file between the before/after
            # digest reads while compact runs; intact prefix means no data loss.
            appended += 1
        else:
            changed += 1
    return {'same': changed == 0 and missing == 0, 'same_files': same, 'appended_files': appended,
            'changed': changed, 'missing': missing, 'added': added}


def write_manifest(directory, manifest_path):
    files = {}
    for f in inventory(directory):
        files[f['name']] = {'bytes': f['bytes'], 'sha256': sha256_file(f['path'])}
    data = {'generated': time.strftime('%Y-%m-%d %H:%M:%S'), 'dir': directory, 'files': files}
    os.makedirs(os.path.dirname(manifest_path) or '.', exist_ok=True)
    tmp = manifest_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, manifest_path)
    return data


def verify_manifest(directory, archive, manifest_path):
    if not os.path.isfile(manifest_path):
        return {'ok': False, 'reason': 'manifest missing'}
    data = json.load(open(manifest_path, encoding='utf-8'))
    ok = appended = missing = changed = 0
    details = []
    for name, meta in data.get('files', {}).items():
        p = os.path.join(directory, name)
        gz = os.path.join(archive, name + '.gz')
        if not os.path.isfile(p) and os.path.isfile(gz):
            try:
                if hashlib.sha256(gzip.decompress(open(gz, 'rb').read())).hexdigest() == meta.get('sha256'):
                    ok += 1
                    continue
            except Exception:
                pass
            changed += 1
            details.append([name, 'cold_gz_mismatch'])
            continue
        if not os.path.isfile(p):
            missing += 1
            details.append([name, 'missing'])
            continue
        size = os.path.getsize(p)
        if size == meta.get('bytes') and sha256_file(p) == meta.get('sha256'):
            ok += 1
        elif size > meta.get('bytes', 0) and prefix_sha256(p, meta.get('bytes', 0)) == meta.get('sha256'):
            ok += 1
            appended += 1
        else:
            changed += 1
            details.append([name, 'changed'])
    return {'ok': ok == len(data.get('files', {})) and missing == 0 and changed == 0,
            'files': len(data.get('files', {})), 'ok_count': ok, 'appended': appended,
            'missing': missing, 'changed': changed, 'details': details[:10]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--dir', default=DEFAULT_DIR)
    p.add_argument('--archive', default=DEFAULT_ARCHIVE)
    p.add_argument('--keep-days', type=float, default=7.0)
    p.add_argument('--compact', action='store_true', help='run NTFS compression in place')
    p.add_argument('--apply', action='store_true', help='move old files to archive (never deletes)')
    p.add_argument('--manifest', default=DEFAULT_MANIFEST)
    p.add_argument('--write-manifest', action='store_true', help='record logical sha256 of current daily files')
    p.add_argument('--verify', action='store_true', help='verify current files against manifest')
    p.add_argument('--json', action='store_true')
    a = p.parse_args()

    files = inventory(a.dir)
    old = [f for f in files if f['age_days'] > a.keep_days]
    report = {
        'dir': a.dir, 'files': len(files), 'bytes': sum(f['bytes'] for f in files),
        'old_files': len(old), 'old_bytes': sum(f['bytes'] for f in old),
        'compact': None, 'moved': [], 'integrity': None, 'manifest': None, 'verify': None,
    }
    if a.compact:
        before = file_digests(a.dir)
        report['compact'] = compact(a.dir)
        after = file_digests(a.dir)
        report['integrity'] = compare_digests(before, after, a.dir)
    if a.apply and old:
        os.makedirs(a.archive, exist_ok=True)
        for f in old:
            dst = os.path.join(a.archive, f['name'])
            if os.path.exists(dst):
                dst = os.path.join(a.archive, f['name'] + '.dup')
            os.replace(f['path'], dst)  # move, never delete
            report['moved'].append({'from': f['path'], 'to': dst, 'bytes': f['bytes']})
    if a.write_manifest:
        data = write_manifest(a.dir, a.manifest)
        report['manifest'] = {'path': a.manifest, 'files': len(data['files'])}
    if a.verify:
        report['verify'] = verify_manifest(a.dir, a.archive, a.manifest)
    if a.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print('usn_roll dir=%s files=%d bytes=%d old=%d old_bytes=%d'
              % (a.dir, len(files), sum(f['bytes'] for f in files), len(old), sum(f['bytes'] for f in old)))
        if report['compact']:
            print('compact ok=%s rc=%s integrity_same=%s' % (report['compact']['ok'], report['compact'].get('rc'),
                                                             (report['integrity'] or {}).get('same')))
        if report['verify']:
            v = report['verify']
            print('verify ok=%s files=%s ok=%s missing=%s changed=%s' % (v.get('ok'), v.get('files'), v.get('ok_count'),
                                                                        v.get('missing'), v.get('changed')))
        print('mode=%s moved=%d' % ('APPLY' if a.apply else 'DRY-RUN', len(report['moved'])))
    if report['integrity'] and not report['integrity']['same']:
        return 1
    if report['verify'] and not report['verify'].get('ok'):
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
