# Desktop launchers

The Windows launcher and the Compose launcher use the same React editor and local API. A Chromium app window gives the editor its own taskbar entry and hides browser controls. The default browser is available as a fallback. Closing that window leaves the worker running.

## Windows 11 x64

Open **Start VMerger.cmd**. VMerger starts in **Local edit** and signs you in. The launcher minimizes once it opens the editor. Restore it from the taskbar for **Open editor**, **AI models**, **Open in browser** or **Stop**.

VMerger tries Chrome first if it opens HTTP links by default in Windows. Otherwise it tries Edge first. If neither is available, the editor opens in your default browser. Sign-in requires a session cookie. If your browser blocks local storage, you can still edit and change the theme for the current window.

In the editor, open **AI models → On this PC** to [install Whisper and Qwen](first-run.md#add-local-ai-on-windows) and enable them for the current session. You can keep editing while the download runs. Finish any active render before switching modes. Choose a provider in the same panel for cloud drafts.

For a custom model server or automated cloud analysis, use **Stop → Advanced** in the launcher. Choose the configured mode and click **Start editing**. These modes require [provider configuration](providers.md#advanced-routes).

The portable test build includes the runtime. Building from [source](local-setup.md#source-checkout) requires development tools. The optional Whisper, Qwen and audio pack installers currently target Windows. Use the same data folder for every mode.

## macOS and Linux

Use a fresh checkout, Python 3.10+ and [Docker Compose](https://docs.docker.com/compose/install/). Make sure the Docker engine is running. On Linux, allow your user to run Docker commands. On macOS, make sure Docker can access the checkout. Run these commands from the repository root.

| Action | Command |
|---|---|
| First run or after upgrading | `python3 scripts/desktop.py --build` |
| Start normally | `python3 scripts/desktop.py` |
| Use a browser tab | `python3 scripts/desktop.py --browser` |
| Start with optional provider suggestions | `python3 scripts/desktop.py --cloud-drafts` |
| Stop the services after finishing edits | `python3 scripts/desktop.py --stop` |

The shell entry points accept the same arguments. Use `sh "Start VMerger.command"` on macOS and `sh start-vmerger.sh` on Linux. For double-click launch on macOS, make the command executable with `chmod +x "Start VMerger.command"` if necessary.

The first run downloads container images and builds the application. Keep ports 8000, 8333 and 55432 free when switching to native Windows services. Compose publishes the editor on `http://127.0.0.1:8000`. The workspace uses the PostgreSQL volume and the media directory configured for this checkout. Stopping preserves both. A different checkout using the same Compose project name can refer to the same database volume. Keep its credentials and media together.

The default mode in a new checkout is **Local edit**. Use **AI models** to connect a hosted model for a single proposed cut. Check [provider controls](providers.md#cloud-drafts) before sending personal media. For a custom deployment, review the existing `.env` and provider configuration first.

## Local sign-in

The launcher creates a random ticket in a private runtime directory. The API accepts it once for 90 seconds. The editor clears the fragment before exchanging the ticket for an HTTP-only session cookie. The permanent workspace key stays out of launch URLs. A fresh launch generates a fresh ticket.

After signing out or if the link expires, choose **Open editor** or run the Compose launcher again. For manual recovery, use **Sign in manually**. On Windows choose **Service details → Copy workspace key**. A server administrator can provide the configured key.

## What has been tested

Windows 11 x64 has a running native test build. The macOS and Linux launchers are source entry points with shell syntax checks and mocked Compose tests. Full starts on those systems, including image compatibility on Apple silicon, remain unverified. There are no signed macOS or Linux installers.
