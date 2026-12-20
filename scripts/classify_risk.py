"""
classify_risk.py - multi-signal deletion-risk classifier for a file inventory JSON.
Read-only. Produces a ranked LOW/MED/HIGH report with the EVIDENCE for each verdict.
Never deletes. Never claims a file is safe to delete - it narrows attention only.

INPUT: a JSON with a "files" list of {path, mb, mtime, ...} (e.g. redline_audit.py report).
Usage: python -I classify_risk.py <inventory.json> [out.json]

Signals (independent, combined - never a single keyword verdict):
  USERDATA : plugin.json / .in_use / workingSpace / workspace / projects / db_storage /
             SharedClientCache/cache/db / skills / prompt.tpl / .mcp.json
  PROGRAM  : .exe/.dll/.pak/node_modules/Programs/browser-engine/plugins/xplugin/node.exe
  REGEN    : ShaderCache/Code Cache/Cache_Data/Logs/Crashpad/npm-cache/_cacache/Temp/
             .tmp/iconcache/diagnosis-/Cache_Data/downloads/.new/update-helper
  ACTIVE   : mtime within --active-hours (default 24h) -> still being written

Risk rules (conservative: doubt -> higher risk):
  HIGH   = USERDATA present, OR PROGRAM present without a strong regen-only suffix
  MED    = unknown / conflicting signals / active-but-regen
  LOW    = REGEN only, no USERDATA, no PROGRAM, and not active
Every verdict carries the matched signals so a human can audit it.
"""
import os, sys, json, time, datetime, collections

BS = chr(92)
def bs(x): return BS + x

IN = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else IN.replace('.json', '_risk.json')
ACTIVE_HOURS = 24

# matched against the lowercased full path (backslash form preserved from JSON)
USERDATA = ('plugin.json', '.in_use', 'workingspace', bs('workspace')+BS, bs('projects')+BS,
            bs('db_storage')+BS, 'sharedclientcache'+bs('cache')+bs('db'), bs('skills')+BS,
            'prompt.tpl', '.mcp.json', bs('modify_backup')+BS)
PROGRAM = ('.exe', '.dll', '.pak', 'node_modules', bs('programs')+BS, 'browser-engine',
           bs('plugins')+BS, bs('xplugin')+BS, 'resources.pak', 'dxcompiler', 'node.exe')
REGEN = ('shadercache', 'code cache', 'cache_data', bs('cache')+BS, 'icache', 'webcache',
         'thumbcache', bs('logs')+BS, bs('log')+BS, 'npm-cache', '_cacache', bs('temp')+BS,
         '.tmp', 'iconcache', 'diagnosis-', bs('downloads')+BS, 'update-helper', '.exe.new')
# strong regen suffixes that override PROGRAM (pure update/cache remnants)
REGEN_OVERRIDE = ('.exe.new', 'update-helper', bs('cache')+BS+'updates', bs('logs')+BS,
                  bs('crashpad')+BS, 'diagnosis-', bs('temp')+BS, '.tmp')

# PROTECTED = must never be deleted (see references/do-not-touch.md).
# Any match overrides every other signal -> HIGH with 'PROTECTED(一定不能动)'.
PROTECTED = (
    'c:/windows/', 'c:/program files', 'pagefile.sys', 'system volume information',
    '$recycle.bin', 'programdata'+bs('package cache'), 'programdata'+bs('microsoft'),
    'documents/wechat files', 'documents'+bs('wechat files'),
    'documents/tencent files', 'documents'+bs('tencent files'),
    'blockouttemp-20261216', 'sharedclientcache'+bs('cache')+bs('db'),
    'sharedclientcache'+bs('cache')+bs('workingspace'), 'sharedclientcache'+bs('cache')+bs('ai_tracker'),
    '.qoder/plugins/cache', '.qoder'+bs('plugins')+bs('cache'),
    '.qoder-cn/plugins/cache', '.qoder-cn'+bs('plugins')+bs('cache'),
    '.workbuddy-ai/plugins/cache', '.workbuddy-ai'+bs('plugins')+bs('cache'),
    'appdata/local/programs', 'appdata'+bs('local')+bs('programs'),
    'appdata/roaming/npm', 'appdata'+bs('roaming')+bs('npm'),
    '/.git/', '/.ssh/', '/node_modules/',
    'usn-monitor/baseline.json', 'usn-monitor'+bs('baseline.json'),
    'daemon_state.json',
)


def signals(path):
    p = path.lower()
    sig = []
    if any(k in p for k in PROTECTED): sig.append('PROTECTED')
    if any(k in p for k in USERDATA): sig.append('USERDATA')
    if any(k in p for k in PROGRAM): sig.append('PROGRAM')
    if any(k in p for k in REGEN): sig.append('REGEN')
    return sig

def risk_of(path, mtime_str, sig):
    now = time.time()
    active = False
    try:
        mt = time.mktime(time.strptime(mtime_str, '%Y-%m-%d %H:%M'))
        active = (now - mt) <= ACTIVE_HOURS * 3600
    except Exception:
        pass
    if 'PROTECTED' in sig:
        return 'HIGH', sig + ['PROTECTED(一定不能动)']
    if active and 'REGEN' in sig and 'USERDATA' not in sig:
        return 'MED', sig + ['ACTIVE<24h(仍在写)']
    if 'USERDATA' in sig:
        return 'HIGH', sig
    if 'PROGRAM' in sig:
        # pure update/cache remnant despite .exe/.dll -> downgrade to MED (not LOW, needs eyeball)
        if any(k in path.lower() for k in REGEN_OVERRIDE):
            return 'MED', sig + ['REGEN-OVERRIDE(更新残留)']
        return 'HIGH', sig
    if sig == ['REGEN']:
        return 'LOW', sig
    return 'MED', sig or ['NO-SIGNAL']


def main():
    inv = json.load(open(IN, encoding='utf-8'))
    files = inv.get('files', [])
    buckets = {'LOW': [], 'MED': [], 'HIGH': []}
    for r in files:
        sig = signals(r['path'])
        risk, ev = risk_of(r['path'], r.get('mtime', ''), sig)
        buckets[risk].append({
            'path': r['path'], 'mb': r.get('mb'), 'mtime': r.get('mtime'),
            'evidence': ev,
        })
    for v in buckets.values():
        v.sort(key=lambda x: -(x.get('mb') or 0))
    report = {
        'classified_at': time.strftime('%Y-%m-%d %H:%M:%S %z'),
        'source': IN, 'active_hours': ACTIVE_HOURS,
        'summary': {
            k: {'files': len(v), 'mb': round(sum(x['mb'] or 0 for x in v), 1)}
            for k, v in buckets.items()
        },
        'buckets': buckets,
        'note': 'Risk narrowing ONLY. Every verdict carries evidence; human audits before any delete. USN/filename-based signals cannot prove content - use pre-delete-exclusive-bytes-audit for that.',
    }
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print('classified %d files -> LOW %d(%.0fMB) MED %d(%.0fMB) HIGH %d(%.0fMB)' % (
        len(files),
        len(buckets['LOW']), report['summary']['LOW']['mb'],
        len(buckets['MED']), report['summary']['MED']['mb'],
        len(buckets['HIGH']), report['summary']['HIGH']['mb']))
    print('report:', OUT)

if __name__ == '__main__':
    main()
