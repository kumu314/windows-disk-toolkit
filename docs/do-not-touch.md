# Do-Not-Touch List

> Rule: if a path matches any entry below, **do not delete, do not move, do not modify**.
> `classify_risk.py` treats matches as `PROTECTED` and returns `HIGH`.

## A. System-level (breaks Windows or is unrecoverable)

| Path | Why |
|---|---|
| `C:\Windows\WinSxS` | Component store; use `DISM /StartComponentCleanup`, never delete by hand |
| `C:\Windows\Installer` | MSI cache; deleting breaks repair/uninstall |
| `C:\Windows\System32`, `SysWOW64`, `servicing`, `Fonts`, `assembly`, `Microsoft.NET`, `SystemApps` | System components |
| `C:\pagefile.sys`, `swapfile.sys` | Paging files; change via system settings |
| `C:\System Volume Information`, `C:\$Recycle.Bin` | Restore points / recycle bin |
| `C:\ProgramData\Package Cache`, `C:\ProgramData\Microsoft` | Installer cache and system data |
| `C:\Program Files`, `C:\Program Files (x86)` | Installed programs |

## B. User data (cannot be regenerated)

| Path | Why |
|---|---|
| `Documents\WeChat Files`, `Documents\Tencent Files` | Chat history and received files |
| `AppData\Roaming\Tencent`, `AppData\Local\Tencent` | WeChat/QQ data |
| Browser profiles (`AppData\Local\Google\Chrome\User Data`, Edge/Firefox equivalents) | Passwords, sessions, history |
| `AppData\Roaming\Microsoft\Crypto`, `AppData\Roaming\Microsoft\Protect` | Keys and DPAPI secrets |
| `AppData\Roaming\Microsoft\Windows\Recent`, `AppData\Roaming\Microsoft\Windows\SendTo` | User shell state |
| `AppData\Local\Programs` | Per-user installed programs |
| `AppData\Roaming\npm` | Global npm packages |

## C. Project and work data

| Path | Why |
|---|---|
| `.git/`, `.svn/`, `.hg/` | Version history; deleting loses uncommitted work |
| `node_modules` inside an active project | Installed dependencies; regenerable but expensive |
| Any path containing `workspace`, `project`, `src`, `docs`, `data` under a user project root | Treat as work data until proven otherwise |
| Local databases (`*.db`, `*.sqlite`, `*.sqlite3`) | May hold the only copy |
| Files modified in the last 24 hours under a project root | Possibly an active session |

## D. Evidence and audit data

| Path | Why |
|---|---|
| `*.jsonl` under the toolkit's `usn/daily` | Audit trail of file activity |
| `facts.jsonl`, `baseline.json`, `daemon_state.json` | State needed for incremental monitoring |
| Any file referenced by a task/ledger/evidence record | Deleting it breaks traceability |

## If in doubt

Treat it as **do-not-touch**. To prove a path is deletable you need:

1. A pre-delete hash and an exclusive-bytes audit (`scripts/exclusive_audit.py` if installed).
2. A disposal gate (`scripts/disposal_gate.py` if installed).
3. Explicit human approval for the exact path.

This toolkit never deletes automatically.
