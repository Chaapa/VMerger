"""Local Docker launcher for macOS, Linux and Windows. Requires only the Python standard library."""

import argparse
import re
import subprocess
import sys
import time
from urllib.request import ProxyHandler, build_opener

if __package__:
    from .configure import ROOT, configure
    from .editor_window import open_editor
else:
    from configure import ROOT, configure
    from editor_window import open_editor


def compose(*args, capture=False):
    return subprocess.run(
        ["docker", "compose", *args],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE if capture else None,
        text=True,
    ).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="Use the default web browser")
    parser.add_argument("--cloud-drafts", action="store_true", help="Enable optional cloud suggestions")
    parser.add_argument("--stop", action="store_true", help="Stop services and keep all project data")
    parser.add_argument("--build", action="store_true", help="Rebuild after a source update")
    args = parser.parse_args()
    if args.stop:
        compose("stop")
        return
    origin = configure()["APP_ORIGIN"]
    if origin != "http://127.0.0.1:8000":
        raise SystemExit("Use the local Compose origin http://127.0.0.1:8000 for this launcher.")
    overrides = ["-f", "compose.yaml", "-f", "deploy/compose.drafts.yaml"] if args.cloud_drafts else []
    compose(*overrides, "up", "-d", *(["--build"] if args.build else []), "api", "worker")
    client = build_opener(ProxyHandler({}))
    for _ in range(90):
        try:
            with client.open(origin + "/readyz", timeout=3) as r:
                if r.status == 200:
                    break
        except OSError:
            pass
        time.sleep(1)
    else:
        raise SystemExit("Editor startup timed out. Check docker compose logs api worker.")
    ticket = compose("exec", "-T", "api", "python", "-m", "vmerger.desktop", capture=True).strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", ticket):
        raise SystemExit("Could not start a local session. Rebuild with --build.")
    if not open_editor(origin, ticket, browser=args.browser):
        raise SystemExit("Could not open the editor. Set a default browser and try --browser.")
    print("VMerger is running. Use python3 scripts/desktop.py --stop to stop it.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError):
        sys.exit(
            "Could not start Docker Compose. Check that Docker is running and the service ports are free."
        )
