"""
facts_index.py - derive a compact "facts" index (path + last event) from the USN
daily logs plus a walk-built FileReferenceNumber (FRN) -> path map.

Read-only: reads logs, stats files. Writes only its own output file.
No admin needed (walk + GetFileInformationByHandle; the daemon that writes the
daily logs already runs elevated).

Usage:
  python -I facts_index.py --roots "D:/projects/app,D:/projects/lib" \
      [--days 1] [--out facts.jsonl] [--sha]

Safety:
- Every path derived from a directory listing is checked with contained_in()
  before it is opened or stat'ed: the resolved path must stay under its declared
  root, and names containing separators or '..' are rejected.
- Only events whose FRN appears in the walk map become facts, so the index is
  scoped to the declared project roots (a whitelist), not the whole volume.
"""
import os, sys, json, ctypes, time, hashlib
from ctypes import wintypes

BS = chr(92)
DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
DEFAULT_OUT = os.path.join(DISKCTL_HOME, 'usn', 'facts.jsonl')

args = sys.argv[1:]
def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default

ROOTS = [r.strip() for r in (opt('--roots') or '').split(',') if r.strip()]
DAYS = int(opt('--days', '1'))
DAILY = opt('--daily', os.path.join(DISKCTL_HOME, 'usn', 'daily'))
OUT = opt('--out', DEFAULT_OUT)
DO_SHA = '--sha' in args
CHANGED_ONLY = '--changed-only' in args
SKIP_DIRS = {'node_modules', '.git', '__pycache__', '.mypy_cache', '$RECYCLE.BIN'}

if not ROOTS:
    sys.exit('need --roots <comma-separated dirs>')

def contained_in(root, candidate):
    """True only if candidate resolves inside root. Rejects separators/'..' names."""
    r = os.path.realpath(root)
    q = os.path.realpath(candidate)
    return q == r or q.startswith(r + os.sep)

def child(root, name):
    """Join one directory entry onto root, refusing anything that could escape."""
    if not name or name in ('.', '..') or os.sep in name or (os.altsep and os.altsep in name):
        return None
    p = os.path.join(root, name)
    return p if contained_in(root, p) else None

k = ctypes.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.restype = wintypes.HANDLE
k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
class BHFI(ctypes.Structure):
    _fields_ = [('attrs', wintypes.DWORD), ('ct', wintypes.FILETIME), ('at', wintypes.FILETIME),
                ('wt', wintypes.FILETIME), ('vsn', wintypes.DWORD), ('szh', wintypes.DWORD),
                ('szl', wintypes.DWORD), ('links', wintypes.DWORD),
                ('idxh', wintypes.DWORD), ('idxl', wintypes.DWORD)]
k.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(BHFI)]
k.CloseHandle.argtypes = [wintypes.HANDLE]

def frn_of(path):
    """Return the NTFS FileReferenceNumber for a path, or None."""
    h = k.CreateFileW(path, 0, 7, None, 3, 0x02000000, None)  # 0 access, share all, BACKUP_SEMANTICS
    if h == ctypes.c_void_p(-1).value or h is None:
        return None
    try:
        info = BHFI()
        if not k.GetFileInformationByHandle(h, ctypes.byref(info)):
            return None
        return (info.idxh << 32) | info.idxl
    finally:
        k.CloseHandle(h)

def build_map():
    """Walk the roots once: FRN -> path (for USN joins) and path -> stat (baseline facts)."""
    m = {}
    inv = {}
    t0 = time.time()
    for root in ROOTS:
        if not os.path.isdir(root):
            continue
        for dp, dn, fn in os.walk(root):
            dn[:] = [d for d in dn if d not in SKIP_DIRS]
            for f in fn:
                p = os.path.join(dp, f)
                if not contained_in(root, p):
                    continue
                try:
                    st = os.stat(p, follow_symlinks=False)
                except OSError:
                    continue
                v = frn_of(p.replace('/', BS))
                if v:
                    m[v] = p
                inv[p] = {
                    'frn': v,
                    'size': st.st_size,
                    'mtime': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime)),
                    'is_dir': bool(getattr(st, 'st_file_attributes', 0) & 0x10),
                }
    return m, inv, round(time.time() - t0, 1)

def day_files():
    if not os.path.isdir(DAILY):
        return []
    out = []
    now = time.time()
    for name in sorted(os.listdir(DAILY)):
        if not name.endswith('.jsonl'):
            continue
        p = child(DAILY, name)
        if not p:
            continue
        try:
            if now - os.stat(p).st_mtime <= DAYS * 86400 + 3600:
                out.append(p)
        except OSError:
            pass
    return out

def load_prev():
    out = {}
    if not os.path.exists(OUT):
        return out
    try:
        with open(OUT, encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                frn = rec.get('frn')
                if frn is not None:
                    out[int(frn)] = rec
    except OSError:
        pass
    return out

def main():
    m, inv, walk_s = build_map()
    prev_by_frn = load_prev()
    facts = {}
    if not CHANGED_ONLY:
        for p, meta in inv.items():
            facts[p] = dict({'path': p, 'ts': '', 'ev': '', 'name': os.path.basename(p)}, **meta)
    rows = rows_with_frn = matched = gone = 0
    older = 0
    uniq_frns = set()
    files = day_files()
    for fp in files:
        try:
            fh = open(fp, encoding='utf-8', errors='replace')
        except OSError:
            continue
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                rows += 1
                frn = r.get('frn')
                if frn is None:
                    older += 1
                    continue
                rows_with_frn += 1
                uniq_frns.add(int(frn))
                p = m.get(int(frn))
                if not p:
                    old = prev_by_frn.get(int(frn))
                    ev = str(r.get('type', ''))
                    if old and old.get('path') not in inv and ('delete' in ev or 'rename_old' in ev):
                        path = old.get('path')
                        if path:
                            facts[path] = dict(old, ts=r.get('ts'), ev=ev, name=r.get('name'),
                                               gone=True, gone_ts=r.get('ts'))
                            gone += 1
                    continue
                matched += 1
                prev = facts.get(p) or {'path': p}
                if not prev.get('ts') or str(r.get('ts', '')) >= str(prev.get('ts', '')):
                    prev.update({'ts': r.get('ts'), 'ev': r.get('type'), 'name': r.get('name')})
                    facts[p] = prev
    for p, rec in facts.items():
        if not any(contained_in(root, p) for root in ROOTS):
            rec['out_of_scope'] = True
            continue
        try:
            st = os.stat(p, follow_symlinks=False)
            rec['size'] = st.st_size
            rec['mtime'] = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))
            rec['is_dir'] = bool(getattr(st, 'st_file_attributes', 0) & 0x10)
            if DO_SHA and not rec['is_dir']:
                with open(p, 'rb') as f:
                    h = hashlib.sha256()
                    for chunk in iter(lambda: f.read(1 << 20), b''):
                        h.update(chunk)
                rec['sha256'] = h.hexdigest()
        except OSError:
            rec['gone'] = True

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        for rec in facts.values():
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    size = os.path.getsize(OUT)
    print(json.dumps({
        'roots': ROOTS, 'days': DAYS, 'changed_only': CHANGED_ONLY,
        'walk_files': len(m), 'walk_seconds': walk_s,
        'log_files': len(files), 'log_rows': rows,
        'rows_with_frn': rows_with_frn, 'unique_frns_in_log': len(uniq_frns),
        'matched_events': matched,
        'older_logs_without_frn': older,
        'gone_facts': sum(1 for rec in facts.values() if rec.get('gone')),
        'facts': len(facts), 'facts_bytes': size, 'out': OUT,
        'sha': DO_SHA,
    }, ensure_ascii=False))

if __name__ == '__main__':
    main()