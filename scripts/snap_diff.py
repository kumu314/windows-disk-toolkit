"""
snap_diff.py - compare two scan_dir.py snapshots (directory-level ledger).

Usage:
  python -I snap_diff.py <before.json> <after.json> [--top N]

Only compares the 'children' size maps and 'total_bytes'; no filesystem paths
are constructed from the JSON content. Prints relative child names and deltas.
"""
import json, sys

a = sys.argv[1]
b = sys.argv[2]
x = json.load(open(a, encoding='utf-8'))
y = json.load(open(b, encoding='utf-8'))
bm = {c['name']: c['bytes'] for c in x.get('children', [])}
am = {c['name']: c['bytes'] for c in y.get('children', [])}
rows = []
for name in set(bm) | set(am):
    rows.append((name, am.get(name, 0) - bm.get(name, 0)))
rows.sort(key=lambda r: (-abs(r[1]), r[0]))
top = int(sys.argv[sys.argv.index('--top') + 1]) if '--top' in sys.argv else 20
print('before=%s total=%.2fGB' % (a, x.get('total_bytes', 0) / 2**30))
print('after =%s total=%.2fGB' % (b, y.get('total_bytes', 0) / 2**30))
print('delta =%+.2fGB' % ((y.get('total_bytes', 0) - x.get('total_bytes', 0)) / 2**30))
for name, d in rows[:top]:
    if abs(d) >= 1 << 20:
        print('  %-40s %+8.2fGB' % (name, d / 2**30))
