# Attendance Sync

Desktop app (Tkinter) that connects to ZK attendance devices, fetches attendance records, merges & dedupes them, and uploads them in batches to the HR sync API.

## Requirements

- Python 3.10+
- Network access to the ZK devices and the sync API

## Setup

1. Create a virtual environment (only needed once):

   ```powershell
   python -m venv .venv
   ```

2. Activate it:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks the script, allow local scripts once:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```

3. Install dependencies:

   ```powershell
   pip install pyzk requests
   ```

   > The package is **`pyzk`** (it imports as `zk`), not `zk`.

## Run the app

```powershell
python app.py
```

The app auto-checks the configured devices and starts a sync ~1.5s after launch. Use **Sync Now** to trigger it manually, and **Debug mode** for verbose logs plus payload/response dumps.

## Quick test script

`attn.py` is a minimal standalone script that connects to a single device and posts to the API:

```powershell
python attn.py
```

## Configuration

- **Devices**: edit the `DEVICES` list at the top of `app.py` (`name`, `ip`, `port`, `password`). Use `password: None` (or `0`) for devices without a comm password.
- **API**: change `API_URL` in `app.py`.
- **Batching / retries**: `BATCH_SIZE`, `MAX_RETRIES`, `RETRY_BACKOFF_SECONDS`, `REQUEST_TIMEOUT`.

## Output files

- `hr_sync_debug.log` — persistent log of every run
- `hr_sync_debug_dumps/` — payloads and server responses saved when debug mode is on

Both are ignored by git.
