# x2notion (Hybrid macOS app)

Files:
- app.py — existing Tkinter GUI (fallback)
- importer.py — import engine
- backend_api.py — local HTTP backend for SwiftUI app
- notion_utils.py — shared Notion URL parsing utilities
- Package.swift + Sources/x2notion — native SwiftUI frontend
- config.json — remembered settings
- requirements.txt — Python dependency list

## Run legacy Tkinter app locally
1. Create / activate a virtual environment
2. Install dependencies:
   pip install -r requirements.txt
3. Launch:
   python3 app.py

On machines where `python3` points to macOS/Xcode Python 3.9, create the virtualenv
with Python 3.12 explicitly instead:
`python3.12 -m venv .venv312`

## Run hybrid native app locally (SwiftUI + Python backend)
1. Create / activate a virtual environment for backend dependencies:
   python3.12 -m venv .venv312
   source .venv312/bin/activate
2. Install backend dependencies:
   pip install -r requirements.txt
3. Launch native app:
   swift run x2notion

## Command-line import (macOS)
The bundle executable also runs imports without opening a window. First save the
connection and policy in the app. Options only affect the current command.

    dist-native/x2notion.app/Contents/MacOS/x2notion import
    dist-native/x2notion.app/Contents/MacOS/x2notion import --previous-month
    dist-native/x2notion.app/Contents/MacOS/x2notion import --from 2026-12-01 --to 2026-12-08 --dry-run

Use `import --help` for every override. The CLI uses the app’s Keychain entries
and saved settings, prints progress and totals, and exits nonzero on failure.
It needs access to an unlocked Keychain. A dry run previews what would be
imported without writing to Notion.

## Local backend API contract
- `GET /health` -> `{"status":"ok"}`
- `GET /selection-policy/default` -> `{"selection_policy_yaml":"..."}`
- `POST /validate-notion-url` with `{"database_url":"..."}` -> `{"database_id":"..."}` (or error)
- `POST /validate-selection-policy` with `{"selection_policy_yaml":"..."}` -> `{"ok":true,"normalized":{...}}` (or error)
- `POST /run-import` with:
  `{"notion_token","x_bearer_token","database_url","username","date_from","date_to","selection_policy_yaml"}`
  -> `{"job_id":"..."}`
- `GET /jobs/{job_id}?since_index=N` -> job state + incremental logs
- `POST /jobs/{job_id}/cancel` -> cancellation request

Run backend standalone:
- `python backend_api.py --host 127.0.0.1 --port 0`

## Notes
- SwiftUI app stores tokens in macOS Keychain and non-secret values in UserDefaults.
- Tkinter app stores settings in config.json next to the source files.
- Tweet duplicate protection expects a Notion rich-text property named "Tweet ID".
- The importer resolves the X numeric user ID automatically from the username.
