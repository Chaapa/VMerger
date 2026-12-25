# Native Windows setup

## Portable application

See the [Windows guide](../README-Windows.md) for the private ZIP, data, backups, updates and troubleshooting. Double-click **Start VMerger.cmd**. The editor opens in **Local edit**. You can [download local models](first-run.md#add-local-ai-on-windows) later in the editor. **Open editor** launches a separate window when possible. **Open in browser** launches a tab. Both sign you in automatically. **Service details** shows each component, the data folder and the launch log. The portable build includes the runtime and defaults to `%LOCALAPPDATA%\VMerger`. A second launch signals the existing manager for that data directory. See the [desktop guide](desktop.md) for macOS and Linux.

## Source checkout

Use Windows 11 x64, Python 3.12 x64 with Tk and Visual Studio Build Tools with Desktop development with C++. Double-click **Start VMerger.cmd** for [guided setup](first-run.md). The first run downloads about 550 MB of pinned tools including Node.js and pnpm, plus Python and web packages. Repeat runs reuse the generated files. The following PowerShell command performs setup, starts the services for a readiness check and stops them.

```powershell
py -3.12 -B -m scripts.launcher --smoke --install
```

For manual development with your own Node.js 24 and pnpm 11.25.0, use these commands from the repository root instead.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe scripts/configure.py
.\.venv\Scripts\python.exe scripts/bootstrap_windows.py
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
.\.venv\Scripts\python.exe -m scripts.launcher --smoke
```

Source mode keeps the root .env, config/ai.toml and .local. The supervisor uses the configured local database, object store and API ports. Fresh installs use 55432, 8333 and 8000. Existing .env values take precedence. Check APP_ORIGIN before launch. The desktop manager deliberately limits all three services to 127.0.0.1. SeaweedFS also needs local ports 9333, 9340, 8888, 12535 and the corresponding gRPC ports including S3, offset by 10000. It runs with master telemetry disabled. Close conflicting services yourself. The launcher checks process creation time, executable, arguments, storage directory and listener identity. It never adopts a process based on a port or PID alone.

`--smoke` waits for migrations, the private bucket, API readiness and the worker queue loop, then stops. For a persistent headless instance use `--headless --no-browser`. From another terminal run the same module with `--stop` to drain work or `--cancel` to cancel an active job and stop. The GUI exposes the same service manager. Use **Stop** before closing the window.

For separate development processes, start with the preparation commands above. Run the following in one terminal.

```powershell
.\.venv\Scripts\python.exe scripts/start_native.py
.\.venv\Scripts\python.exe -m vmerger.initialize
.\.venv\Scripts\python.exe -m uvicorn vmerger.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

In another terminal run `.\.venv\Scripts\python.exe -m vmerger.worker`. Set EDIT_MODE consistently in both processes. For Vite development set APP_ORIGIN to http://127.0.0.1:5173, restart the API and use `pnpm --dir web run dev`. Restore the built app origin before using the launcher. Stop the manual API and worker with Ctrl+C, then run `.\.venv\Scripts\python.exe scripts/start_native.py --stop`. Never remove pgdata or seaweed to fix a port conflict.

## Build and validate the private ZIP

Windows builds use `requirements-windows.lock` for CPython 3.12 x64. When updating a dependency, verify the wheel against its PyPI release metadata and commit its SHA-256 with the corresponding version in `requirements.lock`. Run the lock consistency test in `tests/test_launcher.py`. Check the final ZIP with current antivirus protection before running the archive tests. Stop if the archive is flagged.

```powershell
.\.venv\Scripts\python.exe scripts/build_windows.py
.\.venv\Scripts\python.exe scripts/test_windows.py dist/VMerger-Windows-x64.zip
```

Build inputs include the frozen web lockfile, a SHA-256 verified CPython standalone distribution, pinned wheels, PostgreSQL and a fresh pgvector build against those binaries. The builder stages the application independently of .venv and verifies imports, executables and ZIP CRCs before replacing the output. The dependency list, checksum and Windows report sit beside the ZIP. `--reuse-web` accepts a previously built web/dist. `--wheels` can point at an offline wheelhouse. [Pinned native versions and digests](../scripts/bootstrap_windows.py) include [EDB PostgreSQL](https://www.enterprisedb.com/download-postgresql-binaries), [pgvector](https://github.com/pgvector/pgvector), [SeaweedFS](https://github.com/seaweedfs/seaweedfs/releases), [Gyan FFmpeg](https://www.gyan.dev/ffmpeg/builds/) and [CPython standalone](https://github.com/astral-sh/python-build-standalone).

The test uses a new folder with spaces and a disposable VMERGER_DATA_DIR. The application and database folders use characters supported by the Windows code page. A separate media folder uses Cyrillic on every run. The report records both native folder names and the code page. The child PATH contains System32 only. It refuses to use occupied ports. It verifies V1, V2, re-opening after shutdown, cancellation, worker failure and no orphan processes. The test retains its isolated data under .local/packaging-test for diagnosis. Run the same archive on a clean Windows 11 x64 standard account with networking disabled for an independent acceptance run. The [Windows workflow](../.github/workflows/windows-native.yml) builds and tests without publication.
