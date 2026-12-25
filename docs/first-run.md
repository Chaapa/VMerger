# How to run VMerger from GitHub

[По-русски](first-run-ru.md) · [Back to the README](../README.md)

Start with the built-in sample. You’ll make an eight-second MP4, change its last shot and check that both versions survive a restart. You need internet access for setup. The sample works without personal footage, AI accounts or API keys.

**[Windows without Docker](#windows-11-x64-without-docker)** · **[Docker on Windows, macOS or Linux](#docker-on-windows-macos-or-linux)** · [Check your export](#3-verify-the-first-edit) · [Troubleshooting](#if-something-goes-wrong)

## 1. Download the source

[Download the 5.5.1 RC3 source ZIP](https://github.com/Chaapa/VMerger/archive/refs/tags/v5.5.1-rc.3.zip) and extract the whole folder to a short, writable path. On Windows, for example, use `C:\Video\VMerger-5.5.1-rc.3`. Open the folder containing `README.md`, `compose.yaml` and `Start VMerger.cmd`. Run commands from that folder. The ZIP is source code. It builds the app on your computer.

[Check the download and read the earlier Defender notice](downloads.md). If your antivirus flags a download, leave it in quarantine and stop setup. Keep protection enabled.

If you prefer Git, use a fresh folder.

```sh
git clone --depth 1 --branch v5.5.1-rc.3 https://github.com/Chaapa/VMerger.git VMerger-test
cd VMerger-test
```

Stop any running VMerger instance before you start. Leave existing projects in their original folders. A native checkout creates its own `.env` and `.local`. With Docker, use the separate project name in the commands below to keep your test database separate from a default installation.

## 2. Choose one launch method

### Windows 11 x64 without Docker

Double-click **Start VMerger.cmd** with your normal Windows account. Running it as administrator can leave PostgreSQL unable to read temporary files during setup. Use short paths with English letters and digits for the application and its data. PostgreSQL setup can fail if the system's Windows code page cannot represent a folder name. Your original videos can keep their names.

Before you start, install both prerequisites.

- [Python 3.12 for Windows, 64-bit](https://www.python.org/downloads/release/python-31210/) with **Tcl/Tk** and the **Python launcher** (`py`).
- [Visual Studio Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with **Desktop development with C++**. VMerger uses the compiler to build pgvector.

Keep 4 GB free after installing those tools, plus space for your footage. To check Python and Tk, run this in PowerShell. It should print Python 3.12 and a Tk version.

```powershell
py -3.12 -c "import tkinter, sys; print(sys.version, tkinter.TkVersion)"
```

1. Double-click **Start VMerger.cmd** and accept the first-run setup. Keep the console open. Setup downloads around 550 MB of tools plus Python and web packages. It prepares PostgreSQL, pgvector, SeaweedFS, FFmpeg and the editor. Node.js and pnpm are installed inside the checkout.
2. The editor opens automatically in **Local edit**. You can try the sample immediately. Restore the VMerger window from the taskbar to reopen the editor, open a browser tab or stop the services.
3. For every later launch, use **Start VMerger.cmd**. Add [local models](#add-local-ai-on-windows) or a [cloud provider](providers.md#cloud-drafts) from **AI models** when you need them.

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

The first build pulls the container images and opens the editor at `http://127.0.0.1:8000`. If you open another terminal, set the same `COMPOSE_PROJECT_NAME` again before running any of these commands.

| Action | Windows PowerShell | macOS or Linux |
|---|---|---|
| Reopen the editor | `py -3 scripts/desktop.py` | `python3 scripts/desktop.py` |
| Open a browser tab | `py -3 scripts/desktop.py --browser` | `python3 scripts/desktop.py --browser` |
| Stop the services | `py -3 scripts/desktop.py --stop` | `python3 scripts/desktop.py --stop` |

See [desktop launch details](desktop.md) for platform testing status.

## 3. Verify the first edit

1. Choose **Try sample**. Wait for the timeline, then click **Create cut**. The first export is **V1**, about eight seconds long. Play it and use **Download V1**.
2. Select **Lock first 5 seconds**. The protected range covers the first two shots. In clip 3 choose **D - yellow.mp4** in place of blue, then click **Create cut** again.
3. Switch between **V1** and **V2**. The opening should stay the same and the last shot should change. Download V2.
4. Stop the services, reopen the same copy and confirm that both versions are still there. Closing the editor window alone leaves the services running.

## 4. Try your footage and AI

- Choose **New project → Choose videos**, enter a title, then choose **Create project**. Open **Timeline → Auto montage**, choose a style and duration, and select **Make montage**. Each video can be up to 10 minutes and 1,024 MiB. The 15-minute limit applies to the finished film.
- For **AI models**, choose ChatGPT, OpenRouter or a direct provider key, then **Use for cloud drafts**. Review the inputs under **Timeline → Cloud drafts** before approving a potentially billable request. [Connection details](providers.md#cloud-drafts) cover data sharing and sign-out.

### Add local AI on Windows

1. Open **AI models → On this PC** in the editor. You can do this with a project open.
2. Select **Download models · 3.27 GB**. Allow 6 GB of free space. You can keep editing and close this panel. Leave VMerger running. Reopen the panel to check progress, cancel or retry.
3. When you see **Installed on this PC**, select **Use for auto montage**. Open **Timeline → Auto montage**. Whisper detects Russian speech and Qwen examines sampled frames.
4. To go back, select **AI models → On this PC → Turn off on-device AI** between edits. Your projects and the installed files stay in place. VMerger starts each new session in **Local edit**. You only need to enable the installed models again.

![Optional Whisper and Qwen download in the Windows editor](images/on-device-setup.png)

See [Windows model requirements and larger models](../README-Windows.md#optional-on-device-montage). For GPT, Claude or Gemini, choose the provider in **AI models**. You can skip the local model download.

## If something goes wrong

| Symptom | First check |
|---|---|
| Setup fails on Windows | Run `py -3.12 -B -m scripts.launcher --smoke --install` in PowerShell. It installs missing components, waits for readiness and stops. A successful check ends with **VMerger · Stopped**. Then run the launcher normally. |
| A model download stops | Reopen **AI models → On this PC** and select **Retry download**. VMerger reuses completed model files after verifying them. Standard editing stays available. |
| A port is busy | Stop the other VMerger copy using its launcher. The editor uses port 8000. See the [native port list](local-setup.md#source-checkout). |
| The browser asks for a workspace key | Reopen through **Open editor** or rerun the Docker launcher. A bookmarked URL cannot issue a new ticket. Manual recovery is under **Service details → Copy workspace key** on Windows. |
| The window can’t keep you signed in | Restore the VMerger launcher from the taskbar and choose **Open in browser**. With Docker, run the launcher with `--browser`. Sign-in needs a session cookie. The editor can still open if the browser blocks saved preferences. |
| PostgreSQL or storage fails after moving files | Keep the original credentials, database and media together. Check **Service details → View log** or `docker compose logs --tail=80 api worker`. |

Keep `.env`, `.local`, API keys and media private. Stop VMerger before backing up a native checkout. Docker uses a separate database volume. Avoid deleting volumes when troubleshooting.
