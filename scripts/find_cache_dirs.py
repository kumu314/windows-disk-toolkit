"""
find_cache_dirs.py - read-only: find cache-like directories under a root and size them.
Usage: python -I find_cache_dirs.py <root> <out_json> [topN]
- Walks the tree; when a directory name matches a cache-like pattern, records its
  total size and does NOT descend into it (avoids double counting).
- Skips reparse points. No writes except the output JSON. No deletion.
"""
import os, sys, json, stat, time

root = sys.argv[1]
out = sys.argv[2]
topn = int(sys.argv[3]) if len(sys.argv) > 3 else 60

REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)

# cache-like directory names (case-insensitive exact match)
PATTERNS = {
    'cache', 'caches', 'cache_data', 'cachestorage', 'gpucache', 'code cache',
    'service worker', 'blob_storage', 'crashpad', 'crashdumps', 'crash dumps',
    'dumps', 'logs', 'log', 'tmp', 'temp', 'shadercache', 'dawngraphitecache',
    'dawnwebgpucache', 'gpu cache', 'cacheddata', 'cached data', 'mediacache',
    'imagecache', 'thumbnailcache', 'thumbnails',
}

def is_reparse(entry):
    try:
        st = entry.stat(follow_symlinks=False)
        return bool(st.st_file_attributes & REPARSE) if hasattr(st, 'st_file_attributes') else entry.is_symlink()
    except OSError:
        return True

def dir_size(path):
    """sum file sizes under path (iterative), skip reparse."""
    total = 0
    files = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if is_reparse(e):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
                        files += 1
                except OSError:
                    pass
    return total, files

t0 = time.time()
found = []
stack = [root]
while stack:
    d = stack.pop()
    try:
        it = os.scandir(d)
    except OSError:
        continue
    with it:
        for e in it:
            try:
                if is_reparse(e):
                    continue
                if e.is_dir(follow_symlinks=False):
                    low = e.name.lower()
                    if low in PATTERNS:
                        sz, fc = dir_size(e.path)
                        if sz > 0:
                            found.append({'path': e.path, 'gb': round(sz / 1073741824, 3),
                                          'mb': round(sz / 1048576, 1), 'bytes': sz, 'files': fc})
                    else:
                        stack.append(e.path)
            except OSError:
                pass

found.sort(key=lambda x: -x['bytes'])
res = {'root': root, 'elapsed_s': round(time.time() - t0, 1),
       'count': len(found), 'total_gb': round(sum(x['bytes'] for x in found) / 1073741824, 3),
       'top': found[:topn]}
with open(out, 'w', encoding='utf-8') as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in res.items() if k != 'top'}, ensure_ascii=False))
