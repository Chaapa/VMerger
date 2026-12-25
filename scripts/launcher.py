"""Shared GUI and headless entry point. Source preparation uses the standard library only."""

import argparse
import importlib.util
import json
import os
import queue
import shutil
import struct
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from scripts.configure import ROOT

PORTABLE = (ROOT / "runtime/python.exe").exists()
MODES = {
    "Local edit": "local_edit",
    "Local AI": "local_ai",
    "Cloud AI": "cloud_ai",
}


def acquire(data):
    import msvcrt

    data.mkdir(parents=True, exist_ok=True)
    file = (data / "launcher.lock").open("a+b")
    file.seek(0)
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        file.close()
        (data / "reopen").touch()
        return None
    return file


def log(data, event, detail=""):
    with (data / "launcher.log").open("a", encoding="utf-8") as file:
        file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {event} {detail}\n")


def _error_code(exc):
    code = getattr(exc, "winerror", None)
    return type(exc).__name__ + (f", WinError {code}" if code else "")


def _setup_tools(label, install, *args):
    """Retry short-lived Windows file locks. Completed archives are verified and reused."""
    for attempt in range(3):
        try:
            return install(*args)
        except (OSError, ValueError) as exc:
            locked = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (32, 33)
            if attempt < 2 and locked:
                print(f"Retrying {label} ({_error_code(exc)})", flush=True)
                time.sleep(1 + attempt)
                continue
            raise RuntimeError(
                f"Could not prepare {label} ({_error_code(exc)}). Check your internet connection, "
                "available space and folder permissions. Retry with Start VMerger.cmd."
            ) from exc


def editor_is_current(root):
    """Rebuild the editor after pulling a frontend update into an existing checkout."""
    web = root / "web"
    index = web / "dist/index.html"
    if not index.is_file():
        return False
    built = index.stat().st_mtime_ns
    sources = [web / name for name in ("package.json", "pnpm-lock.yaml", "index.html", "vite.config.ts")]
    sources.extend((web / "src").rglob("*"))
    return all(not p.is_file() or p.stat().st_mtime_ns <= built for p in sources)


def prepare(headless, install):
    if os.name != "nt" or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use Windows x64 with 64-bit Python 3.12 or the portable Windows ZIP.")
    if PORTABLE:
        return
    python = ROOT / ".venv/Scripts/python.exe"
    in_venv = Path(sys.executable).parent == python.parent
    if not in_venv and python.is_file():
        return "restart"
    packages = in_venv and all(
        importlib.util.find_spec(m)
        for m in ("psutil", "psycopg", "dotenv", "fastapi", "boto3", "alembic", "google", "uvicorn", "jwt")
    )
    tools = ROOT / ".local/tools"
    ready = (
        (tools / "postgres/pgsql/lib/vector.dll").exists()
        and (tools / "weed/weed.exe").exists()
        and any((tools / "ffmpeg").glob("*/bin/ffmpeg.exe"))
    )
    web = editor_is_current(ROOT)
    if packages and ready and web:
        return
    if not install:
        if headless:
            raise RuntimeError(
                "Missing source dependencies. Run scripts.launcher --headless --install for setup."
            )
        from tkinter import messagebox

        prompt = (
            "VMerger will rebuild the updated editor. This may download web packages. "
            "Your projects and settings will stay in place. Continue?"
            if packages and ready
            else "VMerger will set up Python packages and download about 550 MB of tools plus web packages "
            "in this folder. Allow 4 GB of free space. Visual Studio C++ Build Tools are required. "
            "Setup may take several minutes. Continue?"
        )
        if not messagebox.askokcancel("VMerger · Source setup", prompt):
            return False
    if shutil.disk_usage(ROOT).free < 4 * 1024**3:
        raise RuntimeError("Free at least 4 GB for the developer setup.")

    from scripts.bootstrap_windows import bootstrap, compiler, web_toolchain

    if not (tools / "postgres/pgsql/lib/vector.dll").exists():
        compiler()

    def run(label, args, env=None):
        print(label, flush=True)
        try:
            subprocess.run(args, cwd=ROOT, check=True, timeout=1800, env=env)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"{label} failed. Check the setup output and docs/first-run.md.") from exc

    if not packages:
        if not python.exists():
            run("Creating the Python environment", [sys.executable, "-m", "venv", ".venv"])
        run(
            "Installing verified Windows packages",
            [
                python, "-I", "-m", "pip", "--isolated", "install", "--disable-pip-version-check",
                "--only-binary=:all:", "--require-hashes", "-r", "requirements-windows.lock",
            ],
        )
    try:
        if not ready:
            native_tools = "PostgreSQL, pgvector, storage and FFmpeg"
            print(f"Preparing {native_tools}", flush=True)
            _setup_tools(native_tools, bootstrap)
        if not web:
            node, pnpm = _setup_tools("Node.js and pnpm", web_toolchain, tools)
            env = dict(os.environ, PATH=str(node.parent) + os.pathsep + os.environ.get("PATH", ""))
            args = [node, pnpm, "--dir", "web"]
            run("Installing editor packages", [*args, "install", "--ignore-scripts", "--frozen-lockfile"], env)
            run("Building the editor", [*args, "run", "build"], env)
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(
            "Could not build pgvector. Check the Visual Studio C++ tools and Windows SDK."
        ) from exc
    if not in_venv:
        return "restart"
    importlib.invalidate_caches()


def describe_error(exc):
    from scripts.native import Attention

    if isinstance(exc, Attention):
        return str(exc)
    if isinstance(exc, PermissionError):
        return "Check write access to the data folder."
    if isinstance(exc, subprocess.TimeoutExpired):
        return "A component timed out. Check disk space and service ports."
    if isinstance(exc, subprocess.CalledProcessError):
        return "A native tool failed. Verify the PostgreSQL 18 installation and data path."
    return "Check the .env configuration and the installed components."


def ai_check(manager):
    if manager.mode == "local_edit":
        return ""
    # Run in the precise environment used by the API and worker, including the private routes.
    check = subprocess.run(
        [
            manager.python,
            "-B",
            "-c",
            "import json;from vmerger.ai_config import public_status; print(json.dumps(public_status()))",
        ],
        cwd=ROOT,
        env=manager.env,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=20,
    )
    from scripts.native import Attention

    if check.returncode:
        raise Attention("Check config/ai.toml and the provider settings.")
    status = json.loads(check.stdout)
    if not status["ai_available"]:
        raise Attention(
            "Configure all roles and credentials. Local AI also requires loopback IPs for every backup."
        )
    return ", ".join(
        sorted(
            {
                entry["provider"]
                for route in status["routes"].values()
                for entry in [route, *route["fallbacks"]]
            }
        )
    )


def headless(args, data):
    from scripts.native import Supervisor

    def report(key, value):
        print(f"{key} · {value}", flush=True)
        log(data, key, value)

    manager = Supervisor(data, PORTABLE, report=report)
    try:
        if args.native and args.stop:
            manager.recover()
            return 0
        manager.start(args.native)
        report("VMerger", "Ready")
        if args.native:
            return 0
        while not (data / "stop").exists() and not (data / "cancel").exists():
            if args.smoke:
                break
            if (data / "reopen").exists():
                (data / "reopen").unlink(missing_ok=True)
                if not args.no_browser:
                    webbrowser.open(manager.origin)
            failed = manager.healthy()
            if failed:
                report(failed, "Needs attention")
                return 1
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        report("Needs attention", type(exc).__name__ + " · " + describe_error(exc))
        if args.native:
            manager.stop()
        return 1
    finally:
        if not args.native:
            manager.stop((data / "cancel").exists())
            report("VMerger", "Stopped")
    return 0


def gui(data, no_browser):
    from tkinter import TclError, messagebox

    from scripts import editor_window
    from scripts.launcher_ui import LauncherView, create_window
    from scripts.native import COMPONENTS, Supervisor
    from vmerger.desktop import issue

    root = create_window()
    events = queue.Queue()
    manager = None
    closing = False

    def open_editor(browser=False, models=False):
        if manager and view.state == "Ready":
            try:
                ticket = issue(manager.run / "handoff")
                if editor_window.open_editor(manager.origin, ticket, browser=browser, models=models):
                    if root.winfo_viewable():
                        root.iconify()
                    return
            except (OSError, webbrowser.Error):
                pass
            messagebox.showinfo(
                "Open editor", f"Open {manager.origin} and use the key under Service details.", parent=root
            )

    def copy():
        if manager and view.state == "Ready":
            try:
                root.clipboard_clear()
                root.clipboard_append(manager.values["APP_TOKEN"])
            except TclError:
                messagebox.showerror("VMerger", "The clipboard is busy. Please try again.", parent=root)
            else:
                view.copied()

    def state(text, message=""):
        log(data, "VMerger", text)
        view.show(text, message, bool(manager and manager.owned))

    def launch():
        nonlocal manager
        if view.state == "Ready":
            open_editor()
            return
        if view.state not in ("Stopped", "Needs attention") or (manager and manager.owned):
            return
        state("Starting", "Checking your setup…")
        manager = Supervisor(data, PORTABLE, MODES[view.mode.get()], lambda k, v: events.put((k, v)))

        def task():
            try:
                if manager.mode != "local_edit":
                    manager.recover()
                    manager.setup()
                    names = ai_check(manager)
                    if manager.mode == "cloud_ai":
                        decision = threading.Event()
                        events.put(("confirm", (names, decision)))
                        decision.wait()
                        if not getattr(decision, "approved", False):
                            events.put(("stopped", "Cloud AI was not enabled."))
                            return
                manager.start()
                events.put(("ready", ""))
            except Exception as exc:
                log(data, "Start failed", type(exc).__name__)
                try:
                    manager.stop()
                except Exception as stop_error:
                    log(data, "Stop failed", type(stop_error).__name__)
                events.put(("failed", describe_error(exc)))

        threading.Thread(target=task, daemon=True).start()

    def stop():
        if not manager or view.state not in ("Ready", "Needs attention"):
            return False
        cancel = False
        busy = (manager.run / "busy").exists()
        if busy:
            choice = messagebox.askyesnocancel(
                "Work in progress",
                "Wait for the current job to finish?\n\n"
                "Yes    Finish, then stop\nNo     Cancel the job and stop\nCancel    Keep VMerger running",
                parent=root,
            )
            if choice is None:
                return False
            cancel = not choice
        state("Stopping", "Waiting for your current job…" if busy and not cancel else "Closing the editor…")

        def task():
            try:
                manager.stop(cancel)
                events.put(("stopped", ""))
            except Exception as exc:
                log(data, "Stop failed", type(exc).__name__)
                events.put(("failed", describe_error(exc)))

        threading.Thread(target=task, daemon=True).start()
        return True

    def close():
        nonlocal closing
        if view.state in ("Starting", "Stopping"):
            closing = True
        elif manager and manager.owned:
            closing = bool(stop())
        else:
            root.destroy()

    def poll():
        nonlocal closing
        while not events.empty():
            key, value = events.get()
            if key in COMPONENTS:
                view.report(key, value)
                log(data, key, value)
            elif key == "confirm":
                names, decision = value
                decision.approved = not closing and messagebox.askokcancel(
                    "Enable Cloud AI?",
                    f"Providers and backups: {names}\n\nNew uploads can be analyzed automatically. "
                    "Video proxies with audio or sampled frames, prompts, scene text, plans and music "
                    "metadata can leave this PC. Providers may charge for each attempt.\n\n"
                    "Enable for this session?",
                    parent=root,
                )
                decision.set()
            elif key == "ready":
                state("Ready", value)
                if closing:
                    stop()
                elif not no_browser:
                    open_editor()
            elif key == "failed":
                closing = False
                state("Needs attention", value)
            elif key == "stopped":
                view.mode.set("Local edit")
                state("Stopped", value)
                if closing:
                    root.destroy()
                    return
        if (data / "reopen").exists():
            (data / "reopen").unlink(missing_ok=True)
            root.deiconify()
            root.lift()
            if view.state == "Stopped" or (view.state == "Ready" and not no_browser):
                launch()
        root.after(200, poll)

    interrupted = None

    def monitor():
        nonlocal interrupted
        if view.state == "Ready" or (interrupted and view.state == "Needs attention" and manager.owned):
            if manager.mode == "local_edit":
                enabled = (manager.run / "on-device").is_file()
                view.report("AI", "Whisper + Qwen" if enabled else "Off · Local edit")
            failed = manager.healthy()
            if failed and interrupted != failed:
                interrupted = failed
                view.report(failed, "Needs attention")
                log(data, failed, "Needs attention")
                state("Needs attention", f"{failed} stopped responding. Stop and restart VMerger.")
            elif not failed and interrupted:
                view.report(interrupted, "Ready")
                state("Ready", "All services are available again.")
                interrupted = None
        else:
            interrupted = None
        root.after(3500, monitor)

    view = LauncherView(
        root,
        data,
        MODES,
        COMPONENTS,
        launch,
        stop,
        copy,
        lambda: open_editor(True),
        lambda: open_editor(models=True),
    )
    root.protocol("WM_DELETE_WINDOW", close)
    launch()
    root.update_idletasks()
    left = max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2)
    top = max(0, (root.winfo_screenheight() - root.winfo_reqheight()) // 3)
    root.geometry(f"+{left}+{top}")
    root.after(200, poll)
    root.after(3500, monitor)
    root.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser()
    for flag in ("headless", "smoke", "native", "install", "no-browser", "stop", "cancel"):
        parser.add_argument("--" + flag, action="store_true")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    data = (
        Path(os.environ.get("VMERGER_DATA_DIR", Path(os.environ.get("LOCALAPPDATA", ".")) / "VMerger"))
        if PORTABLE
        else ROOT / ".local"
    ).resolve()
    cli = args.headless or args.smoke or args.native or args.stop or args.cancel
    if (args.stop or args.cancel) and not args.native:
        if (data / "launcher.lock").exists():
            (data / ("cancel" if args.cancel else "stop")).touch()
        return 0
    lock = acquire(data)
    if lock is None:
        if cli:
            print("Already running")
        return 0
    try:
        for name in ("stop", "cancel", "reopen"):
            (data / name).unlink(missing_ok=True)
        result = prepare(cli, args.install)
        if result is False:
            return 0
        if result == "restart":
            lock.close()
            exe = "python.exe" if cli else "pythonw.exe"
            return subprocess.call(
                [ROOT / ".venv/Scripts" / exe, "-B", "-m", "scripts.launcher", *sys.argv[1:]]
            )
        if cli:
            return headless(args, data)
        gui(data, args.no_browser)
        return 0
    except Exception as exc:
        log(data, "Launcher error", _error_code(exc.__cause__ or exc))
        message = (
            str(exc)
            if isinstance(exc, RuntimeError)
            else "Check Python 3.12, tool installation and folder access."
        )
        if cli:
            print(message)
        else:
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                0, message + f"\nLog: {data / 'launcher.log'}", "VMerger · Needs attention", 16
            )
        return 1
    finally:
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
