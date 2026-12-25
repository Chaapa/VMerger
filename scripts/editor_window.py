"""Launch a standalone Chromium window when available, with a default-browser fallback."""

import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path


def _windows_http_handler():
    # Read the user's choice only to order known browsers. Never run a registry command.
    import winreg

    path = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return winreg.QueryValueEx(key, "ProgId")[0].lower()
    except OSError:
        return ""


def browsers():
    if sys.platform == "win32":
        paths = ["Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"]
        if _windows_http_handler().startswith("chromehtml"):
            paths.reverse()
        for path in paths:
            for folder in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
                if root := os.getenv(folder):
                    yield Path(root, path)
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
