"""Launch a standalone Chromium window when available, with a default-browser fallback."""

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path


def browsers():
    if sys.platform == "win32":
        for folder in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
            if root := os.getenv(folder):
                yield Path(root, "Microsoft/Edge/Application/msedge.exe")
                yield Path(root, "Google/Chrome/Application/chrome.exe")
    elif sys.platform == "darwin":
        for folder in (Path("/Applications"), Path.home() / "Applications"):
            for name in ("Google Chrome", "Microsoft Edge", "Chromium"):
                yield folder / f"{name}.app/Contents/MacOS/{name}"
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            if command := shutil.which(name):
                yield Path(command)


def open_editor(origin, ticket, *, browser=False, models=False):
    url = f"{origin}/#launch={ticket}" + ("&models=1" if models else "")
    if not browser:
        for exe in browsers():
            if exe.is_file():
                try:
                    subprocess.Popen(
                        [str(exe), f"--app={url}"],
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    return True
                except OSError:
                    continue
    return webbrowser.open(url)
