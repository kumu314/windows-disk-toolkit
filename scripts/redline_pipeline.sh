#!/usr/bin/env bash
# redline_pipeline.sh - one command from "disk near red line" to a ranked deletion-risk report.
# Read-only: scans, classifies, reports. NEVER deletes anything.
# Usage:
#   bash redline_pipeline.sh [threshold_GB] [days] [min_MB] [roots]
# Examples:
#   bash redline_pipeline.sh              # C free <20GB, last 3 days, >=20MB, common dirs
#   bash redline_pipeline.sh 20 3 20 "$HOME"
# Output: $DISKCTL_HOME/redline/redline_report.json + redline_report_risk.json
#         plus a human-readable view (UTF-8) at $DISKCTL_HOME/redline/redline_view.txt
set -u
SK="$(cd "$(dirname "$0")" && pwd)"
OUT="${DISKCTL_HOME:-$HOME/.diskctl}/redline"
mkdir -p "$OUT"
THRESH="${1:-20}"
DAYS="${2:-3}"
MINMB="${3:-20}"
ROOTS="${4:-}"

echo "=== redline pipeline: threshold=${THRESH}GB days=${DAYS} min=${MINMB}MB ==="
python -I "$SK/redline_audit.py" --free-threshold "$THRESH" --days "$DAYS" --min-mb "$MINMB" \
  --out "$OUT/redline_report.json" ${ROOTS:+--roots "$ROOTS"} || exit 1
echo
# guard: the audit report must exist and be readable before classifying (avoids reading a stale/empty file)
python -I - "$OUT/redline_report.json" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding='utf-8'))
except Exception as e:
    sys.exit('audit report unreadable: %s' % e)
if 'files' not in d:
    sys.exit('audit report malformed: missing files')
print('audit report OK: %d files, %d bytes total' % (len(d['files']), d.get('total_mb', 0)))
PY
python -I "$SK/classify_risk.py" "$OUT/redline_report.json" "$OUT/redline_report_risk.json" || exit 1
echo
# Human-readable UTF-8 view (terminal GBK cannot print emoji/box chars).
python -I - "$OUT/redline_report_risk.json" "$OUT/redline_report.json" "$OUT/redline_view.txt" <<'PY'
import json, sys
risk_src, audit_src, dst = sys.argv[1], sys.argv[2], sys.argv[3]
d = json.load(open(risk_src, encoding='utf-8'))
a = json.load(open(audit_src, encoding='utf-8'))
lines = []
w = a['water']['C:/']
lines.append('RED LINE: C free %.2f GB | audit %s' % (w['free_gb'], d['classified_at']))
for k in ('LOW','MED','HIGH'):
    s = d['summary'][k]
    lines.append('=== %s: %d files %.0f MB ===' % (k, s['files'], s['mb']))
    for r in d['buckets'][k][:15]:
        lines.append('%8.1fMB %s [%s] %s' % (r['mb'], r['mtime'], ','.join(r['evidence']), r['path']))
lines.append('NOTE: risk narrowing only. Human audits before any delete. No files were deleted.')
open(dst,'w',encoding='utf-8').write('\n'.join(lines))
print('view:', dst)
PY
echo "=== DONE. Review the view file, then decide what to delete (each delete needs your approval). ==="
