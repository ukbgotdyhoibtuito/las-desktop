# Local AI Studio Desktop

New, independent Windows desktop application. The previous web app's agent mode is a functional reference only; its interface and implementation are not reused.

## First milestone
- Native PySide6 desktop shell with a slide-out navigation drawer.
- Local Ollama runtime started on loopback only.
- App-owned model directory and streaming local chat.
- SQLite chat/settings persistence and a permission-gate foundation.

Later milestones: full agent tool execution, per-action approvals, projects and memory, PDF/file understanding, image generation/processing, transcription, benchmarking and Windows packaging.

## Portable storage
All application-managed data is stored below `data/` beside the executable/source:
- `data/studio.sqlite3`: chats, settings, memories, projects and audit records.
- `data/models/ollama/`: models downloaded by this app.
- `data/attachments/`, `data/outputs/`, `data/cache/`, `data/logs/`, `data/tmp/`.

The app does not silently redirect data into AppData, LocalAppData, Documents, a browser profile or a cloud service. It refuses to start if its own folder is not writable.

Deleting the **whole application folder** removes the app-managed data. Deleting only the executable does not remove sibling data files. This is logical deletion, not a guarantee of forensic erasure from SSD wear-levelling, Windows paging, antivirus records or backups.

## Runtime policy
The app starts its own Ollama process on `127.0.0.1:11435`, sets `OLLAMA_MODELS` to the app-owned model directory, and disables cloud features with `OLLAMA_NO_CLOUD=1`. Model downloads occur only after the user explicitly starts them.

## Run from source
Requires Windows 10/11 and Python 3.11+.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m las_desktop
```

Put the Ollama executable in `runtime/ollama/ollama.exe` or make it available on PATH. Run from a writable extracted folder, not Program Files.

## Scope
Image generation, media processing, transcription, and the full agent execution loop are not yet implemented in this first milestone and will be added in later iterations. See `docs/SECURITY.md`.
