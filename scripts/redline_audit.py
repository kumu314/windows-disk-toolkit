"""
redline_audit.py - when disk hits a RED LINE, list large recently-added files
with FULL PATHS and SIZES so you can decide exactly what to delete.
Read-only. Never deletes anything.

Rationale: USN journal records names only (no path/size), so it is good for
"what changed" but too noisy for "what to delete". This tool scans mtime +
size directly, which gives actionable full paths.

Usage:
  python -I redline_audit.py [--free-threshold GB] [--days N] [--min-mb MB]
                             [--roots %USERPROFILE%/Downloads,...] [--out report.json]
  Default: threshold=20GB, days=3, min=20MB, roots = user Downloads/Desktop/
           Documents + the user profile (top-level only via scan_dir if exists).
  If free space >= threshold, prints "NO RED LINE" and exits without scanning.
"""
import os, sys, json, time, shutil, datetime, collections

def opt(name, default=None):
    return sys.argv[sys.argv.index(name)+1] if name in sys.argv else default

THRESHOLD = float(opt('--free-threshold', '20'))   # GB
DAYS = int(opt('--days', '3'))
MIN_MB = float(opt('--min-mb', '20'))
DISKCTL_HOME = os.environ.get('DISKCTL_HOME') or os.path.join(os.path.expanduser('~'), '.diskctl')
OUT = opt('--out', os.path.join(DISKCTL_HOME, 'redline', 'redline_report.json'))
ROOTS = [r for r in opt('--roots', '').split(',') if r]

if not ROOTS:
    u = os.path.expanduser('~').replace(chr(92), '/')
    # Measured 2026-12-20: 60/60 large recent files lived in AppData + hidden app dirs,
    # NOT in Downloads/Desktop/Documents/Videos (those returned 0). Default to where
    # space actually grows; pass --roots <home> for the full deep scan.
    ROOTS = [u + '/AppData', u + '/.workbuddy-ai', u + '/.qoder', u + '/.qoder-cn',
             u + '/.trae-cn', u + '/.cache', u + '/.docker']

cut = time.time() - DAYS * 86400
REPARSE = 0x400
# Evidence tags only (NOT a delete verdict). Human decides with content audit.
CACHE_HINT = ('shadercache', 'code cache', 'cache_data', '\\cache\\', 'icache',
              'webcache', 'thumbcache', 'crashpad', 'diagnosis-', '\\logs\\',
              '.log', 'npm-cache', '_cacache', '\\temp\\', '.tmp', 'iconcache')
UPDATE_HINT = ('\\update\\', '.exe.new', 'update-helper', 'sandbox_runtime\\downloads')
PROGRAM_HINT = ('.exe', '.dll', '.pak', 'node_modules', '\\programs\\', 'browser-engine',
                '\\plugins\\', '\\xplugin\\')
WORKDATA_HINT = ('\\workspace\\', '\\projects\\', '\\workingspace\\', '\\sharedclientcache\\cache\\db\\')

def size_of(p):
    try:
        s = os.stat(p, follow_symlinks=False)
        if getattr(s, 'st_file_attributes', 0) & REPARSE:
            return None
        return s.st_size, s.st_mtime
    except OSError:
        return None

rows = []
for root in ROOTS:
    if not os.path.isdir(root):
        continue
    for dp, dn, fn in os.walk(root):
        try:
            if getattr(os.stat(dp, follow_symlinks=False), 'st_file_attributes', 0) & REPARSE:
                dn[:] = []
                continue
        except OSError:
            continue
        for f in fn:
            p = os.path.join(dp, f)
            info = size_of(p)
            if not info:
                continue
            sz, mt = info
            if mt >= cut and sz >= MIN_MB * 1048576:
                low = p.lower()
                tags = []
                if any(k in low for k in CACHE_HINT): tags.append('缓存/日志特征')
                if any(k in low for k in UPDATE_HINT): tags.append('更新包特征')
                if any(k in low for k in WORKDATA_HINT): tags.append('疑似工作数据(勿轻删)')
                if any(k in low for k in PROGRAM_HINT): tags.append('程序文件(勿轻删)')
                rows.append({'path': p, 'mb': round(sz/1048576, 1),
                             'mtime': time.strftime('%Y-%m-%d %H:%M', time.localtime(mt)),
                             'tags': tags or ['未识别-需人工判断']})
rows.sort(key=lambda r: -r['mb'])

# disk water level
water = {}
for d in ('C:/', 'D:/'):
    t, u, f = shutil.disk_usage(d)
    water[d] = {'total_gb': round(t/2**30, 1), 'free_gb': round(f/2**30, 2),
                'used_pct': round(u/t*100, 1)}
redline = water['C:/']['free_gb'] < THRESHOLD

report = {
    'audit_at': time.strftime('%Y-%m-%d %H:%M:%S %z'),
    'thresholds': {'free_gb': THRESHOLD, 'days': DAYS, 'min_mb': MIN_MB},
    'water': water,
    'redline_hit': redline,
    'roots_scanned': ROOTS,
    'files_found': len(rows),
    'total_mb': round(sum(r['mb'] for r in rows), 1),
    'by_tag': dict(collections.Counter(t for r in rows for t in r['tags'])),
    'files': rows,
}
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, 'w', encoding='utf-8') as f:
    json.dump(report, f, ensure_ascii=False, indent=1)

print('RED LINE %s | C free %.2fGB (threshold %.1fGB)' % ('HIT' if redline else 'not hit', water['C:/']['free_gb'], THRESHOLD))
print('scanned %d roots, found %d files >=%.0fMB from last %d days, total %.1fMB'
      % (len(ROOTS), len(rows), MIN_MB, DAYS, report['total_mb']))
print('by tag:', report['by_tag'])
for r in rows[:40]:
    print('%9.1fMB %s %-30s %s' % (r['mb'], r['mtime'], ','.join(r['tags']), r['path']))
print('report:', OUT)
