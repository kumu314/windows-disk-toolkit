# Windows Disk Toolkit

**Read-only disk audit, red-line triage, and an NTFS USN-based "facts" index for Windows.**

This toolkit answers three questions without deleting anything:

1. **Where did the space go?** — directory/cache/pagefile scans.
2. **What changed recently?** — an elevated NTFS USN Journal daemon records file creates, renames, and deletes from logon to shutdown.
3. **What is the current state of my project files?** — `facts_index.py` joins USN events back to full paths via NTFS File IDs (FRN), producing a sub-megabyte JSONL index and a ≤200-token state digest.

> Safety first: every command is read-only by default. `cleanup_admin.ps1` is the only destructive script and requires Administrator + typing `YES`; it is excluded from normal workflows. For the "do not touch" rules see [docs/do-not-touch.md](docs/do-not-touch.md).

## Requirements

- Windows 10/11 on NTFS
- Python 3.10+ (`python -I` is used throughout)
- PowerShell 5.1+ (for the scheduled-task installer)
- Administrator only for `fsutil usn readJournal` (the daemon runs elevated; normal commands do not)

## Quick start

```powershell
git clone https://github.com/kumu314/windows-disk-toolkit.git
cd windows-disk-toolkit

# 1) What is the disk situation?
python -I scripts/diskctl.py water
python -I scripts/diskctl.py scan D:/ 2

# 2) Find cache-class directories (read-only)
python -I scripts/diskctl.py cache C:/Users/<you> 20

# 3) Red-line scan: large recently-added files with full paths
python -I scripts/diskctl.py redline --threshold 20 --days 3 --min-mb 20
```

Outputs go to `%USERPROFILE%\.diskctl` by default (override with `DISKCTL_HOME`).

## Continuous USN monitoring

Run **once, elevated**:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\install_usn_task.ps1
```

This registers the scheduled task `USN-FileMonitor` (AtLogOn, highest privileges). From logon to shutdown it polls the C: and D: USN journals every 20 seconds and appends events to:

```
%USERPROFILE%\.diskctl\usn\daily\YYYY-MM-DD.jsonl
```

Each event contains `name`, `reason`, `ts`, and the NTFS File Reference Number (`frn`, `pfrn`). The daemon handles journal rollover by clamping to the oldest retained USN and logging a gap note.

Uninstall:

```powershell
Unregister-ScheduledTask -TaskName USN-FileMonitor -Confirm:$false
```

## Compile facts from USN + the file tree

```powershell
# Index a whitelist of project roots (walk once, join USN events by FRN)
python -I scripts/diskctl.py facts --roots "D:/projects/app,D:/projects/lib" --days 1

# Human digest: file counts, bytes, changed count, last activity
python -I scripts/diskctl.py state --base D:/projects

# JSON for tooling
python -I scripts/diskctl.py state --base D:/projects --json
```

Measured on a real machine (2026-12-21): **3,763 files → 0.85 MB facts**, state digest **228 characters ≈ 114 tokens** (172 tokens with intent counts), walk **3.3 s**, end-to-end latency from file creation to queryable fact **~38 s**.

## Commands

| Command | What it does | Destructive? |
|---|---|---|
| `diskctl.py water` | Disk headroom + RAM/pagefile snapshot | No |
| `diskctl.py scan <root> [depth]` | Directory size tree → JSON | No |
| `diskctl.py cache <root> [topN]` | Cache-class directories → JSON | No |
| `diskctl.py usn` | Query the daemon's daily JSONL | No |
| `diskctl.py usn-roll` | NTFS-compress daily logs; move >7-day files to archive | No |
| `diskctl.py usn-cold` | Lossless gzip cold archive (sha256-verified before removing original) | No |
| `diskctl.py facts --roots ...` | Build the FRN→path facts index | No |
| `diskctl.py state --base ...` | ≤200-token state digest | No |
| `diskctl.py redline` | Red-line scan + risk classification + report | No |
| `diskctl.py gate <dir>` | Runtime-directory disposal gates | No |
| `diskctl.py exclusive --delete ...` | Pre-delete sha256 exclusive-byte audit | No |
| `diskctl.py admin` | Recycle-bin / WinSxS cleanup | **YES** |

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DISKCTL_HOME` | `%USERPROFILE%\.diskctl` | State, logs, daily USN files, facts output |
| `DISKCTL_BASE` | current directory | Base for `board_state.py` grouping |
| `DISKCTL_SKILL_ROOTS` | empty | Extra skill roots (separated by `;`) for `gate`/`exclusive` lookups |

## How the facts index works

```
NTFS USN Journal (elevated daemon, 20 s poll)
   └─ daily/YYYY-MM-DD.jsonl: name · reason · frn · pfrn · ts
          │
          ▼
facts_index.py
   ├─ walk whitelist roots (normal user) → FileReferenceNumber → full path map
   ├─ join USN events by frn; drop everything outside the whitelist
   └─ facts.jsonl: one row per existing file (path / ts / ev / size / mtime / is_dir)
          │
          ▼
board_state.py → 4-line digest
```

This is the "ledger as a compiler" idea: file facts are derived from the filesystem, not typed by a human. Only the non-derivable intent ("why") still needs a person.

## Honest limitations

- **Pre-existing logs are not backfilled**: events recorded before `frn` was added (2026-12-21 in the original deployment) cannot be resolved to full paths.
- **Deleted-file tombstones need one prior snapshot**: `facts_index.py` builds its FRN map from the *current* file tree; a deleted file can only be resolved if the previous `facts.jsonl` already recorded its FRN. The first run after a deletion cannot reconstruct the path.
- **USN journal capacity**: C: may keep only ~32 MB (a few hours of heavy churn). If the machine sleeps or the daemon is stopped, a rollover gap is possible. The daemon logs it; it cannot recover what the journal dropped.
- **Facts index is a snapshot**: re-run it after changes; it is deterministic and cheap (sub-megabyte).
- **This is not a backup tool**: it records that a file existed; it never stores file contents.

## Repository layout

```
scripts/     diskctl entry + scanners + USN daemon + facts index + state digest
docs/        workflow, do-not-touch rules, pitfalls
.github/     CI (py_compile + diskctl help)
```

## License

MIT — see [LICENSE](LICENSE).
