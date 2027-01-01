"""
scan_dir.py - read-only directory size scanner (os.scandir based).
Usage: python -I scan_dir.py <root> <out_json> [max_depth]
- Skips reparse points (junctions/symlinks) to avoid double counting and loops.
- No writes except the output JSON. No deletion.
- Faster than PowerShell Get-ChildItem -Recurse (5-10x), works when a full disk
  makes recursive PowerShell scans time out.
"""
import os, sys, json, stat, time

root = sys.argv[1]
out = sys.argv[2]
max_depth = int(sys.argv[3]) if len(sys.argv) > 3 else 2

if max_depth < 0:
    sys.exit('max_depth must be non-negative')
if not os.path.isdir(root):
    sys.exit('scan root is not a directory: %s' % root)

REPARSE = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)

def is_reparse(entry):
    try:
        st = entry.stat(follow_symlinks=False)
        return bool(st.st_file_attributes & REPARSE) if hasattr(st, 'st_file_attributes') else entry.is_symlink()
    except OSError:
        return True

t0 = time.time()
errors = 0
skipped = 0
files = 0

def walk(path, depth):
    """Count the full subtree, but retain display rows only up to max_depth."""
    global errors, skipped, files
    total = 0
    children = []
    try:
        it = os.scandir(path)
    except OSError:
        errors += 1
        return 0, children
    with it:
        for e in it:
            try:
                if is_reparse(e):
                    skipped += 1
                    continue
                if e.is_dir(follow_symlinks=False):
                    s, nested = walk(e.path, depth + 1)
                    if depth < max_depth:
                        row = {'name': e.name, 'gb': round(s / 1073741824, 3), 'bytes': s}
                        if nested:
                            row['children'] = nested
                        children.append(row)
                    total += s
                elif e.is_file(follow_symlinks=False):
                    sz = e.stat(follow_symlinks=False).st_size
                    total += sz
                    files += 1
            except OSError:
                errors += 1
    children.sort(key=lambda row: (-row['bytes'], row['name']))
    return total, children

total, children = walk(root, 0)
result = {
    'root': root,
    'taken_at': time.strftime('%Y-%m-%d %H:%M:%S %z'),
    'total_bytes': total,
    'total_gb': round(total / 1073741824, 3),
    'files': files,
    'skipped_reparse': skipped,
    'errors': errors,
    'elapsed_s': round(time.time() - t0, 1),
    'children': children,
}
with open(out, 'w', encoding='utf-8') as f:
    json.dump(result, f, ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in result.items() if k != 'children'}, ensure_ascii=False))
