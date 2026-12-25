"""Run the same setup, build and ZIP test under the Windows runner's standard user token."""

import ctypes
import os
import subprocess
import sys
import traceback
from pathlib import Path

import psutil


def report_database(log):
    """Report startup checks for the test cluster only. Never print its command line."""
    for pidfile in [
        Path(".local/pgdata/postmaster.pid"),
        *Path(".local/packaging-test").glob("*/*/pgdata/postmaster.pid"),
    ]:
        if not pidfile.is_file():
            continue
        fields = pidfile.read_bytes().splitlines()
        proc = psutil.Process(int(fields[0]))
        args = proc.cmdline()
        data = Path(args[args.index("-D") + 1]) if "-D" in args else None
        exe = Path(proc.exe())
        expected = (
            Path(".local/tools") if pidfile.parts[1] == "pgdata" else pidfile.parents[2] / "VMerger/tools"
        ) / "postgres/pgsql/bin/postgres.exe"
        print(
            "PostgreSQL process checks",
            dict(
                exe_path=exe == expected.absolute(),
                exe_file=expected.is_file() and exe.is_file() and expected.samefile(exe),
                command_has_data_dir=data is not None,
                data_path=data is not None and data.resolve() == pidfile.parent.resolve(),
                start_delta_seconds=round(proc.create_time() - int(fields[2]), 2),
                listening=any(
                    s.status == "LISTEN" and s.laddr == ("127.0.0.1", int(fields[3]))
                    for s in proc.net_connections(kind="tcp")
                ),
            ),
            file=log,
        )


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
            try:
                report_database(log)
            except Exception:
                traceback.print_exc(file=log)
    marker = Path("windows-test.tmp")
    marker.write_text(str(status), encoding="ascii")
    marker.replace("windows-test.done")
    return status


if __name__ == "__main__":
    sys.exit(main())
