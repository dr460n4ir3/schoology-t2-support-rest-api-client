# Schoology API Client: How It Was Built

How the app works inside: its parts, how a request travels through them, how data is stored and kept safe,
and how it is tested and shipped. It's written for anyone who will maintain or extend the code.

For how to use the app, see [USER_GUIDE.md](USER_GUIDE.md) and [FAQ.md](FAQ.md).

---

## 1. Goals

The app replaces Postman for Schoology T2 support. These goals shaped every choice below:

| Goal | What it led to |
| --- | --- |
| Support staff, not engineers, use it | Double-click launchers, a browser UI, plain-English errors and tips |
| Keys and student data must stay safe | Keychain storage, encrypted local files, redaction everywhere text leaves the window |
| The team shares requests | One small file per request in git, so changes are easy to review and merge |
| Works on Windows and Mac | Pure Python, no OS-specific UI toolkit |
| Nothing is hosted | Runs on `127.0.0.1` on each person's computer |
| Safe by default | Read-only for AI and the tester; confirmation before bulk runs that change data |

---

## 2. Technology

| Part | Choice | Why |
| --- | --- | --- |
| Language | Python 3.10+ | Easy to read and maintain, and it runs everywhere |
| UI | [NiceGUI](https://nicegui.io) | Builds a web UI in Python only, with no JavaScript build step |
| HTTP | `requests` + `requests-oauthlib` | Standard HTTP library, with OAuth 1.0 signing |
| Company networks | `truststore` | Uses the Windows / macOS certificate store, needed behind SSL inspection |
| Secrets | `keyring` | Mac Keychain, Windows Credential Manager |
| Local encryption | `cryptography` (Fernet) | Encrypts environments, results and recent lookups |
| AI tools | `mcp` | Model Context Protocol server, so AI tools can use saved requests |
| Documents | `pypdf` | Reads PDFs for the local AI knowledge base |
| Local AI | Ollama (optional) | Runs models on the computer; nothing goes to an outside service |
| Tests | `pytest` | About 130 tests, with a fake API and a fake GitHub |
| Builds | PyInstaller (via `nicegui-pack`) | Stand-alone `.exe` / `.app` for people without Python |
| CI | GitHub Actions | Tests on every push; builds and releases on version tags |

No database, web framework or vector database is used. Everything is plain JSON files and Python.

---

## 3. Layout

```
Launch API Client.bat / .command   double-click launchers (create .venv, install, start)
run_app.py                          entry point for the stand-alone build
restclient/                         all of the app's code
collections/                        the team's shared requests, one file per request
examples/                           example environments and CSVs
tests/                              automatic tests
docs/                               this guide and the user guide
.github/workflows/build.yml         tests, builds and releases
```

### Modules in `restclient/`

The code is split so that **one engine serves every front end**. The UI, the command line, the Bulk Runner,
the AI server and the Collection Tester all send requests through `engine.py`, so they behave the same way.

```
          ui.py        cli.py       mcp_server.py      assistant.py
            │            │                │                 │
            ├────────────┴───────┬────────┴─────────────────┘
            │                    │
       runner.py  tester.py   engine.py  ◄── variables.py, models.py
       cleaner.py               │
            │                   ├── redact.py / privacy.py   (hide secrets and personal data)
            │                   └── requests / OAuth
            │
   workspace.py ── storage.py ── collection_files.py   (collections in git)
                         └──── vault.py, secret_store.py (encrypted files, keychain)
```

| Module | Job |
| --- | --- |
| `__main__.py` | Starts the app; if it's already running, just opens a new browser tab |
| `ui.py` | The NiceGUI interface: header, sidebar tree, tabs, Tools menu, dialogs |
| `engine.py` | Resolves a request, adds auth, sends it, follows redirects and pages, makes cURL |
| `variables.py` | `{{variable}}` substitution and precedence; finds missing variables |
| `models.py` | Data classes: `Collection`, `Folder`, `Request`, `Environment`, `Auth`, `KV` |
| `collection_files.py` | Reads and writes a collection as a folder tree, one file per request |
| `storage.py`, `workspace.py` | Load and save collections and environments; in-memory lookup by name |
| `vault.py` | Encrypts files in the app folder (Fernet) |
| `secret_store.py` | Keychain / Credential Manager access |
| `redact.py` | Hides known secrets and anything that looks like a credential in outgoing text |
| `privacy.py` | Finds personal fields in JSON responses by name and hides them |
| `local_data.py` | Lists and deletes personal data the app kept on the computer |
| `runner.py` | Bulk Runner: one or more requests per CSV row, with chaining and checks |
| `tester.py` | Collection Tester: file checks plus read-only test sends |
| `cleaner.py` | Collection Cleaner: swaps hard-coded ids and hosts for `{{variables}}` |
| `key_guard.py` | Finds keys typed into requests, moves them to the environment, and runs the git commit check |
| `cases.py` | Case #s and districts: names (`District · Label`) and new environments made from an existing one |
| `guide.py` | Reads `docs/APP_GUIDE.md` for the in-app Guide (the ? buttons). **New to the code? Read `docs/APP_GUIDE.md` first**: it says what each part of the app is for |
| `postman.py` | Postman v2.1 import and export |
| `support.py` | Error tips, Copy for ticket, connection test, recent lookups |
| `updater.py` | Update check, `git pull` updates, last-updated time |
| `launcher.py` | Database tool: runs the user's own sign-in commands, opens connection files |
| `mcp_server.py` | AI tools over MCP (Copilot, Open WebUI, others) |
| `assistant.py`, `knowledge.py`, `ollama.py`, `ollama_service.py` | Local AI chat with a document knowledge base |
| `copilot_setup.py` | Writes the Copilot MCP config file |
| `team.py` | In-app git sharing (built, turned off by default) |
| `cli.py` | Command line: `list`, `check`, `send`, `run` |
| `config.py` | Settings and file locations |
| `assets/` | The logo: a dark-S version for light mode, a white-S version for dark mode, and the browser-tab icon |

---

## 4. How a request is sent

Every front end calls `engine.execute(request, collection, environment, settings)`:

1. **Resolve** (`engine.resolve`, `variables.py`)
   - Builds the variable scope. Later wins: collection variables < environment variables < run-time values
     (CSV columns, values from the CLI or AI, values extracted from earlier responses).
   - Blank values count as "not set", so the app warns instead of calling `/users/`.
   - Picks the auth (`variables.effective_auth`): the request's own; if it says "inherit", the environment's
     override; otherwise the collection's. That's how one OneRoster collection uses OAuth 2.0 for one SIS and
     OAuth 1.0 for another.
   - Fills `{{variables}}` into the URL, params, headers, body and auth.
2. **Prepare** (`engine.prepare`): builds a `requests` request and adds auth:
   - **OAuth 1.0**: HMAC-SHA1, HMAC-SHA256 or PLAINTEXT signing (Schoology; older OneRoster 1.1 servers).
   - **OAuth 2.0 client credentials**: fetches a token from `token_url`, caches it until it expires, then
     fetches a new one (OneRoster on PowerSchool and others).
   - **Bearer**, **Basic** and **API key**.
3. **Send** (`engine.send`)
   - Follows redirects by hand and **re-signs** each hop, because Schoology answers some calls (e.g.
     `/users/me`) with a 303 and the OAuth signature is tied to the URL.
   - Records the status, time, size, headers and body in a `Result`.
4. **All pages** (`engine.send_all_pages`): for OneRoster lists, follows `limit`/`offset`, `Link: next` and
   `X-Total-Count`, then merges the pages into one list.
5. **Show or save**: the UI shows the real response. Anything that leaves the window goes through
   `redact.py` and `privacy.py` first (see section 6).

The engine registers every secret it uses with `redact.py`, so later text can be scrubbed of them.

---

## 5. Storage

### Collections: one file per request, in git
```
collections/
  Schoology API/
    _collection.json     name, description, auth, variables, order of items
    Users/
      _folder.json       name, description, order
      Get user.json      one request
```
- A request file needs only `name`, `method` and `url`.
- A file with a typo is skipped and named. The rest still load.
- Saving rewrites only files whose meaning changed, so git diffs show only real edits.
- Ids are stable (from the file path when a file has none), so hand-added files work.
- Keys typed on a request's Auth tab are never written to the file. `has_plain_secrets` blocks real secrets.
- Personal data typed into a request body is kept out of the file. The full body goes to an encrypted
  `request-bodies.json` in the app folder and is put back on load.
- Deletes copy to `SchoologyAPIClient/trash` first.

A git copy uses the repo's `collections/` folder. The stand-alone build uses `SchoologyAPIClient/collections`
instead.

### Everything personal: the app folder
`~/SchoologyAPIClient` (Windows: `C:\Users\<you>\SchoologyAPIClient`), or `RESTCLIENT_HOME` to override:

| File / folder | What | Protected by |
| --- | --- | --- |
| `environments/` | Base URLs, ids, settings per district | Fernet encryption |
| Keychain / Credential Manager | Keys, secrets, passwords, the encryption key | The OS password store |
| `results/` | Bulk Runner results | Encryption; personal fields hidden |
| `recent.json` | Last 10 lookups (URLs kept as `{{variables}}`) | Encryption |
| `request-bodies.json` | Request bodies with personal data | Encryption |
| `knowledge/` | Local AI documents and vectors | Stays on the computer |
| `settings.json` | App settings | Not secret |
| `trash/`, logs | Deleted items, the log (redacted) | — |

`vault.py` creates one encryption key per computer and keeps it in the keychain, so copied files can't be read
elsewhere. Older plain-text files are read and re-saved encrypted.

---

## 6. Safety and privacy layers

| Layer | Where | What it does |
| --- | --- | --- |
| Keychain | `secret_store.py` | Secrets never sit in plain files |
| Encryption | `vault.py` | Local files are unreadable off this computer |
| Redaction | `redact.py` | Hides registered secrets, `Authorization` headers, `access_token`, `oauth_signature` and similar in copies, downloads, cURL, ticket text, logs, results and AI input |
| Personal data | `privacy.py` | Finds fields like `email`, `name_first`, `givenName`, `birthDate` by name. Always hidden in saved files and AI input. On screen and in copies, controlled by a setting, with a red warning line |
| Delete my data | `local_data.py` | Lists and deletes recent lookups, results, bodies and matching downloads |
| Key guard on save | `key_guard.py`, `ui.py` | Save is refused when a request or collection holds a real key; *Move to my environment* swaps in `{{variables}}` |
| Key guard on commit | `.githooks/pre-commit`, `key_guard.py` | `clean_staged` swaps real keys in the files being committed for `{{variables}}` (in the commit and on disk); only a key inside body text stops the commit. The app sets `core.hooksPath` on start (`team.turn_on_key_check`) |
| Key guard on open | `storage.py` (`_clean_shared_files`), `key_guard.clean_folder` | Every load of the shared collections folder swaps real keys in its files for `{{variables}}` before reading them; values are dropped, never kept or logged |
| Key guard on import | `ui.py` (`handle_import`), `key_guard.clean` | A Postman or app import is cleaned the same way before it is saved |
| Why a 404 | `support.py` (`why_not_found`), `ui.py` (`explain_404`) | After a 404 on a OneRoster GET, up to a few one-record GETs with the same sign-in tell which it is: wrong address (the usual OneRoster paths are tried and the one that answers is offered), an id that isn't there, or a list the SIS doesn't have. Also used by Test connection and Copy for ticket |
| Share check | `collection_files.py`, `tester.py`, tests | A collection with a real key fails the file check and the CI tests |
| AI limits | `mcp_server.py` | GET/HEAD/OPTIONS only and saved requests only, unless turned on; secrets never returned; responses truncated |
| Write guard | `runner.py`, `tester.py` | Bulk runs that change data ask first; the tester never sends them |
| Lockout guard | `tester.py` | Stops after 3 refused sign-ins in a row |

---

## 7. Feature internals

### Bulk Runner (`runner.py`)
- Each CSV column becomes a variable for that row.
- Several requests run in order per row. `--extract "id=data.id"` saves values from one response for the
  next request in the same row.
- Expected-status checks (`200`, `2xx`), a delay between calls, retry on 429, and stop on first failure.
- Results are written as a UTF-8 CSV with a BOM, so Excel opens it cleanly.

### Collection Tester (`tester.py`)
- **File check** (no network): `check_folder` loads every collection folder and reports files that won't
  load, saved secrets, duplicate ids, empty URLs, JSON bodies that don't parse (with `{{vars}}` swapped out
  first) and hard-coded ids (from the cleaner).
- **Test run**: sends each GET/HEAD/OPTIONS request through `engine.execute`, using the same auth as the Send
  button. A request is skipped if it can change data, or if it needs variables or keys the environment
  lacks. It retries 429, stops after 3 refused sign-ins, and keeps no response bodies.
- **Results**: 2xx is **Works**; 400, 404, 422 and 429 are **Check**; 401, 403, 405, 5xx and errors are
  **Broken**.
- `tests/test_collection_tools.py` runs the file check on the repo's `collections/`, so CI rejects a broken or
  leaky collection.

### Collection Cleaner (`cleaner.py`)
- **What counts as an id**: 3 or more digits, or a GUID. In full URLs, the server part is skipped.
- It also checks params whose names look like ids (`user_id`, `school_uids`, `sourcedId`), and full server
  addresses that match an environment value.
- **Variable names, best first**:
  1. a variable in the chosen environment with that value;
  2. the name this collection already uses after the same word (`schools/{{school_id}}`);
  3. a name all other collections agree on (a clash, like Schoology vs OneRoster, means none is used);
  4. an alias (`building` means a school);
  5. the word before the id, made singular, plus `_id` (`buildings/123` gives `{{building_id}}`).
- Fixes are applied path, then params, then host, so the positions stay right. The old values can be added
  to the environment so the requests keep working.

### Postman import (`postman.py`)
Reads Postman v2.1 collections and environments: folders, auth (OAuth 1, OAuth 2, bearer, basic, API key),
params, headers and bodies. Exports go the other way.

### Updates and version (`updater.py`, `__init__.py`)
- A git copy checks its own `origin` and updates with `git pull`. No repo address is hard-coded, so moving the
  repo needs no code change.
- The stand-alone build checks GitHub Releases, using the address stamped in at build time.
- **Last updated** reads `.git/logs/HEAD` for the last pull, merge, clone, rebase or reset.
- `__version__` is shown in the header and raised with every code change (fix: 1.2.0 to 1.2.1; feature:
  1.2.1 to 1.3.0).

### AI
- **MCP server** (`mcp_server.py`): tools `list_collections`, `list_requests`, `list_environments`,
  `preview_request`, `send_saved_request`, `run_bulk`, `create_request`, `send_http_request` and
  `search_knowledge_base`. It uses the same engine and safety switches.
- **Local assistant** (`assistant.py`): an Ollama model gets the same tools. To keep small models reliable,
  it offers API tools only when the question is a real lookup, lists only requests that fit the chosen
  environment, and fixes mixed-up request names before calling.
- **Knowledge base** (`knowledge.py`): documents are split into chunks and embedded with `nomic-embed-text`,
  then stored as a float32 matrix. Search is a plain dot product, which is fast enough for a few thousand
  chunks.

### Database tool (`launcher.py`)
A generic "run my sign-in commands, then open a connection file" launcher. Commands run in the user's login
shell. The app never reads connection files, so it never sees database passwords. Nothing company-specific
is in the code; each user types their own setup, which stays in their local settings.

---

## 8. Starting the app

1. `Launch API Client.bat` / `.command` creates `.venv` on first run.
2. It installs `requirements.txt` only when that file has changed since the last install.
3. It runs `python -m restclient`.
4. `__main__.py` checks the port (default 8765). If the app is already running, it opens a tab to it.
   Otherwise it starts NiceGUI on `127.0.0.1` and opens the browser.
5. The ⏻ button stops the background server.

---

## 9. Tests, builds and releases

**Tests** (`tests/`, about 130):
- `test_core.py`: a local mock API for OAuth 1 and 2, paging, redirects, the runner and Postman.
- `test_support.py`: keychain, redaction, tips, ticket text, connection test, recent lookups, updates.
- `test_privacy.py`: personal-data hiding.
- `test_team.py`: file format, sharing between two clones, clashes, undo.
- `test_collection_tools.py`: tester and cleaner, plus the check of every collection in the repo.
- `test_assistant.py`, `test_ollama_service.py`, `test_copilot_setup.py`, `test_launcher.py`: AI and tools,
  using fakes.

Run them:
```
.venv\Scripts\python -m pytest -q            (Mac: .venv/bin/python -m pytest -q)
.venv\Scripts\python -m restclient.cli check (collection files only)
```

**CI** (`.github/workflows/build.yml`):
- Every push to `main`: install and run the tests.
- A `v*` tag: also builds Windows, Intel Mac and Apple-chip Mac zips with PyInstaller, and publishes a
  Release.
- **Run workflow**: builds without publishing.

**Local builds**: `build_exe.bat` (Windows) and `build_app.command` (Mac).

---

## 10. Extending it

| To add | Do this |
| --- | --- |
| A collection | No code. Import it or drop its folder into `collections/`, then run the Cleaner and Tester |
| An auth type | Add it to `Auth` in `models.py`, sign it in `engine.prepare`, add an editor in `ui.py`'s `AuthEditor`, map it in `postman.py`, register its secrets with `redact.py`, and add a test |
| A Tools menu page | Add an entry to `TOOLS` in `ui.py`, build its panel, and update the app guide in `assistant.py` |
| An AI tool | Add a function in `mcp_server.py`; respect the write and ad-hoc switches |
| Help for a new feature | Add or edit a `##` topic in `docs/APP_GUIDE.md` (keep its hidden `<!-- id: ... -->` line). Put `self.help_button("topic id")` beside the new area in `ui.py`. To make **Show me where** point at a control, give it a `g-...` class and name it in the topic's `spot` |
| A personal-data field | Add its name in `privacy.py` |
| A setting | Add a field to `Settings` in `config.py`; it is saved to `settings.json` automatically |

Before sharing a code change:
1. Raise `__version__` in `restclient/__init__.py`.
2. Run the tests.
3. Update the README and these docs if what people see has changed.
