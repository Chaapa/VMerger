# First run from GitHub

[По-русски](first-run-ru.md) · [Back to the README](../README.md)

Use the sample to make two short MP4 exports. You can try it before you supply any footage, AI accounts or API keys. The first setup needs internet access.

## 1. Get an empty workspace

[Download the source ZIP](https://github.com/Chaapa/VMerger/archive/refs/heads/main.zip) and extract the whole folder to a short, writable path. On Windows, for example, use `C:\Video\VMerger-main`. Open the folder containing `README.md`, `compose.yaml` and `Start VMerger.cmd`. Run commands from that folder. The ZIP is source code. It builds the app on your computer.

If you prefer Git, use a fresh folder.

```sh
git clone --depth 1 https://github.com/Chaapa/VMerger.git VMerger-test
cd VMerger-test
```

Stop any running VMerger instance before you start. Leave existing projects in their original folders. A native checkout creates its own `.env` and `.local`. With Docker, use the separate project name in the commands below to keep your test database separate from a default installation.

## 2. Choose one launch method

### Windows 11 x64 without Docker

Install [Python 3.12 x64](https://www.python.org/downloads/release/python-31210/) with Tk and the Python launcher, and [Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with **Desktop development with C++**. The C++ tools build pgvector. Allow 4 GB of free space after installing the prerequisites, plus space for your footage. These checks should print the Python and Tk versions in PowerShell.

```powershell
py -3.12 -c "import tkinter, sys; print(sys.version, tkinter.TkVersion)"
```

1. Double-click **Start VMerger.cmd** and accept the first-run setup. Keep the console open. Setup downloads around 550 MB of tools plus Python and web packages. It prepares PostgreSQL, pgvector, SeaweedFS, FFmpeg and the editor. Node.js and pnpm are installed inside the checkout.
2. Select **Edit locally → Start editing**. The launcher minimizes and opens the editor with automatic sign-in. Restore the launcher from the taskbar for **Open editor**, **Open in browser** or **Stop**.
3. On later launches, open the same **Start VMerger.cmd**.

![Three ways to start editing on Windows](images/launcher-start.png)

### Docker on Windows, macOS or Linux

Install Python 3.10+ and [Docker Compose](https://docs.docker.com/compose/install/). Start the Docker engine. Use this method for the local editor and optional cloud drafts. The bundled Whisper and Qwen installers target native Windows. The commands below give this test its own database volume. Keep the same name when reopening or stopping it. For another independent test use a new name and folder.

**Windows PowerShell**

```powershell
$env:COMPOSE_PROJECT_NAME = "vmerger-first-run"
py -3 scripts/desktop.py --build
```

**macOS or Linux**

```sh
export COMPOSE_PROJECT_NAME=vmerger-first-run
python3 scripts/desktop.py --build
```

The first build pulls the container images. The editor opens at `http://127.0.0.1:8000`. Run the same command without `--build` to open it again, or replace that flag with `--stop` to stop the services. Set the project name again if you open another terminal. [Desktop launch details](desktop.md) include platform testing status.

## 3. Verify the first edit

1. Choose **Try sample**. Wait for the timeline, then click **Create cut**. The first export is **V1**, about eight seconds long. Play it and use **Download V1**.
2. Select **Lock first 5 seconds**. The protected range covers the first two shots. In clip 3 choose **D - yellow.mp4** in place of blue, then click **Create cut** again.
3. Switch between **V1** and **V2**. The opening should stay the same and the last shot should change. Download V2.
4. Stop the services, reopen the same copy and confirm that both versions are still there. Closing the editor window alone leaves the services running.

## 4. Try your footage and AI

- Choose **New project → Choose videos**, enter a title, then choose **Create project**. Open **Timeline → Auto montage**, choose a style and duration, and select **Make montage**. Each video can be up to 10 minutes and 1,024 MiB. The 15-minute limit applies to the finished film.
- For optional **On-device AI**, stop the native Windows launcher and run **Install local AI.cmd**. After installation, choose **On-device AI → Start editing**. See [model downloads and storage](../README-Windows.md#optional-on-device-montage).
- For **AI models**, choose ChatGPT, OpenRouter or a direct provider key, then **Use for cloud drafts**. Review the inputs under **Timeline → Cloud drafts** before approving a potentially billable request. [Connection details](providers.md#cloud-drafts) cover data sharing and sign-out.

## If something goes wrong

| Symptom | First check |
|---|---|
| Setup fails on Windows | Run `py -3.12 -B -m scripts.launcher --smoke --install` in PowerShell. It installs missing components, waits for readiness and stops. A successful check ends with **VMerger · Stopped**. Then run the launcher normally. |
| A port is busy | Stop the other VMerger copy using its launcher. The editor uses port 8000. See the [native port list](local-setup.md#source-checkout). |
| The browser asks for a workspace key | Reopen through **Open editor** or rerun the Docker launcher. A bookmarked URL cannot issue a new ticket. Manual recovery is under **Service details → Copy workspace key** on Windows. |
| PostgreSQL or storage fails after moving files | Keep the original credentials, database and media together. Check **Service details → View log** or `docker compose logs --tail=80 api worker`. |

Keep `.env`, `.local`, API keys and media private. Stop VMerger before backing up a native checkout. Docker uses a separate database volume. Avoid deleting volumes when troubleshooting.
