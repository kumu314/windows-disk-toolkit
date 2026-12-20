# Disk Triage Workflow

> A read-only ladder: measure first, narrow second, prove before deleting.
> `diskctl.py` is the entry point; every step below maps to one subcommand.

## 0. Baseline

```powershell
python -I scripts/diskctl.py water
```

Record free bytes, RAM, and pagefile allocation. A shrinking free-space number with a large pagefile usually means Windows expanded the pagefile, not that a cleanup failed.

## 1. Where is the space?

```powershell
python -I scripts/diskctl.py scan D:/ 2
python -I scripts/diskctl.py cache C:/Users/<you> 20
```

- `scan` gives a directory size tree (JSON).
- `cache` finds cache-class directories (`Cache`, `Code Cache`, `Crashpad`, `ShaderCache`, `logs`, `Temp`, ...) and records their size without descending into them again.

## 2. What changed recently?

When free space crosses your red line:

```powershell
python -I scripts/diskctl.py redline --threshold 20 --days 3 --min-mb 20
```

This scans mtime + size directly and returns full paths and sizes. It is deliberately **evidence-only**: it tags cache/log/update/program/work-data signals but never says "safe to delete".

For a continuous event stream, install the USN daemon (see README) and query:

```powershell
python -I scripts/diskctl.py usn --type create --limit 50
python -I scripts/diskctl.py usn --type delete --limit 50
```

## 3. Classify risk

```powershell
python -I scripts/diskctl.py redline   # produces redline_report_risk.json
```

`classify_risk.py` combines independent signals:

- `USERDATA`: plugin data, `.in_use`, working spaces, local databases
- `PROGRAM`: `.exe`, `.dll`, `node_modules`, browser engines
- `REGEN`: shader caches, code caches, crash dumps, package caches
- `ACTIVE<24h`: still being written
- `PROTECTED`: matches the do-not-touch list → always `HIGH`

Rules are conservative. `LOW` means "look here first", not "delete this".

## 4. Prove before deleting

Use the companion skills/scripts if available:

- `exclusive_audit.py` — sha256 reverse lookup: does any other live file share these bytes?
- `disposal_gate.py` — runtime-directory gates (process locks, references, reparse points)
- `runtime-dir-disposal` — three-gate disposal procedure

If you cannot prove exclusivity and regenerability, stop. The toolkit never deletes automatically.

## 5. Record the outcome

Write down the before/after readings: free bytes, directory size, file count, and what was skipped. A cleanup that cannot state its denominator is not a measurement.

## Red-line principle

- **Red line** is a trigger to *look*, not a license to *delete*.
- The cheapest safe win is usually a cache directory that is already regenerating.
- The most expensive mistake is deleting user data that looks like a cache (local DBs inside `SharedClientCache`, plugin working spaces).
- When in doubt, use [do-not-touch.md](do-not-touch.md).
