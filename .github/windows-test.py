"""Run the same setup, build and ZIP test under the Windows runner's standard user token."""

import ctypes
import os
import subprocess
import sys
import traceback
from pathlib import Path


def main():
    os.chdir(Path(__file__).resolve().parents[1])
    os.environ["PYTHONUTF8"] = "1"
    status = 1
    with Path("windows-test.log").open("x", encoding="utf-8") as log:
        try:
            if ctypes.windll.shell32.IsUserAnAdmin():
                raise RuntimeError("Run these checks without administrator rights.")
            for args in (
                ["-m", "scripts.launcher", "--smoke", "--install"],
                ["scripts/build_windows.py", "--reuse-web"],
                ["scripts/test_windows.py", "dist/VMerger-Windows-x64.zip"],
            ):
                print("Running", *args, file=log, flush=True)
                subprocess.run(
                    [sys.executable, "-B", "-u", *args],
                    check=True,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                )
            status = 0
        except Exception:
            traceback.print_exc(file=log)
    marker = Path("windows-test.tmp")
    marker.write_text(str(status), encoding="ascii")
    marker.replace("windows-test.done")
    return status


if __name__ == "__main__":
    sys.exit(main())
