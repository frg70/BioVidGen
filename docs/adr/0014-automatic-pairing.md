# ADR-0014: Pair the extension with the local backend automatically

Status: **Decided: B, automatic pairing** (owner, 2026-12-11: "can you make it add automatically instead of the user having to put it in?"). Built: `POST /api/v1/pair`, `BIOVIDGEN_PAIRING=manual` to turn it off on shared or lab computers, the panel pairs itself when it has no token or its token is refused; the pairing card stays as the fallback. Earlier: A, keep copying (owner, 2026-12-10), with a button that copies a Windows+R command to open the token in Notepad. Revisit with the installer (option D).

## Context
To pair today, the student opens `%LOCALAPPDATA%\BioVidGen\token` in File Explorer, copies 64 characters and pastes them into the panel. On 2026-12-10 the owner saw this live and asked for pairing to be automatic and easy for ordinary students.

The backend checks every request in this order (`backend/src/biovidgen/security.py`):
1. **Host** is `127.0.0.1:8765`, which blocks DNS rebinding.
2. **Origin** is on the allowlist (`chrome-extension://<id>` for allowed extension ids).
3. **Token** matches the one in the data folder.

Who could try to reach the backend, and what stops them:
| Caller | Can it send our extension's Origin? | Can it read the token file? | What stops it today |
|---|---|---|---|
| A web page (even after the student clicks "Permitir" on the Local Network Access prompt, S2) | No. The browser sets Origin, and a page cannot claim a `chrome-extension://` origin | No | Origin allowlist |
| Another browser extension | No. Its origin carries its own id | No | Origin allowlist |
| A program on the same computer, same OS user | Yes (it can forge headers) | **Yes** (same user) | Nothing; it reads the file |
| A program run by another OS user | Yes | No (0600 on POSIX; per-user `%LOCALAPPDATA%` on Windows) | Token |

So against the web, the Origin allowlist is what does the work. The token adds protection only against other OS users on a shared computer.

## Options
| Option | How it works | Upside | Cost | What gets hard |
|---|---|---|---|---|
| A. Keep copying (today) | Student copies the file into the panel | Nothing to build | Students in the pilot will get stuck here | Onboarding: the plan's NFR asks for a ≤15-minute install |
| **B. Automatic pairing for the allowed extension** | When the panel finds no token, it calls `POST /api/v1/pair` with no token. The backend answers the token only if the Host and Origin checks pass, which only an allowlisted extension id can do. It logs every pairing (runId, extension id). Every other route still requires the token | Zero clicks: the panel says "Conectado" the first time | One route without a token. On a computer shared by several OS users, another user's program could forge our Origin and get this user's token while this user's backend is running | Anything that weakens the Origin check (a wrong allowlist, or a browser bug that lets a page set Origin) now also hands out the token |
| C. One-click pairing page | The backend opens `http://127.0.0.1:8765/pair` on first start. The page sends the token to the extension through `externally_connectable` (a new manifest key). The student clicks "Enlazar" | Needs a click, so a forged request alone is not enough | A new manifest key, a page, and a backend that opens the browser | Store review of `externally_connectable`; the page must not leak the token to other pages |
| D. Native messaging | The installer registers a native host; the extension starts and talks to it without HTTP | No token or port at all | `nativeMessaging` permission and an OS registry entry per browser; belongs to packaging (ADR-0010 step 5) | Build per OS; the installer is not built yet |

## Recommendation
**B now, D when the installer is built.** B removes the step students cannot do, and against web pages and other extensions it is as strong as today, because the Origin allowlist already decides who gets in. Its one weakening is on shared computers, where another OS user's program could forge the Origin and get the token. Two mitigations:
- `BIOVIDGEN_PAIRING=manual` turns B off on shared or lab computers, which the runbook will say;
- every pairing is logged, so it can be audited.

Not done: removing the token. It stays the session credential for every other route, so the existing checks and tests (BE0-SEC-02/03, BE1-SEC-01) do not change.

## Consequences
- Good: first use goes from 3 manual steps to none. The pairing card stays as a fallback when automatic pairing is off or fails.
- Bad: one route answers without a token. A new stop-ship test is needed: `/api/v1/pair` refuses a web Origin, a missing Origin, `null`, another extension's id, a wrong Host, and any call when pairing is set to manual.
- Still manual for ordinary users, outside this ADR: starting the program (`uv run biovidgen`) and listing the extension's id (`BIOVIDGEN_EXTENSION_IDS`). Both go away with the installer (ADR-0010 step 5): it starts the program with the computer and has the Chrome Web Store id built in.

## Revisit when
- the installer exists (move to D);
- the pilot shows shared computers (computer labs) are common;
- a browser lets pages set or spoof the `Origin` of an extension.
