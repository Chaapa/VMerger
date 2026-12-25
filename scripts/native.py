"""Windows service lifecycle. The launch lock is held for the supervisor's lifetime."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

import psutil

from scripts.configure import ROOT, configure

HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOOPBACK = "127.0.0.1"
COMPONENTS = ("PostgreSQL", "Storage", "API", "Worker", "FFmpeg", "AI")


class Attention(RuntimeError):
    """Only fixed actionable messages may be shown or logged."""


def bootstrap_share():
    # initdb pastes the share path into SQL using the Windows ANSI code page.
    # Stage only public SQL/timezone files, never credentials or the database.
    for parent in (
        Path(tempfile.gettempdir()),
        Path(os.environ["SystemRoot"]) / "Temp",
        Path(os.environ["ProgramData"]),
    ):
        if parent.is_absolute() and str(parent).isascii():
            try:
                return tempfile.TemporaryDirectory(prefix="vmerger-", dir=parent)
            except OSError:
                continue
    raise Attention("Set TEMP to a writable ASCII path for initial PostgreSQL setup.")


def free_space(path, minimum=1024**3):
    if shutil.disk_usage(path).free < minimum:
        raise Attention(f"Free at least {minimum // (1024**2)} MB on the data drive and try again.")
    with tempfile.TemporaryFile(dir=path):
        pass


def free_port(port):
    with socket.socket() as sock:
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((LOOPBACK, port))
        except OSError:
            raise Attention(
                f"Port {port} is in use. Close the other service or check your .env ports."
            ) from None


def identity(process):
    return {
        "pid": process.pid,
        "created": process.create_time(),
        "exe": process.exe(),
        "args": process.cmdline(),
    }


def same_process(record):
    try:
        p = psutil.Process(record["pid"])
        if identity(p) == record:
            return p
    except (psutil.Error, KeyError, OSError):
        pass
    return None


def same_executable(actual, expected):
    """Windows can report an 8.3 path for a child of a native launcher."""
    try:
        return expected.samefile(actual)
    except (OSError, ValueError):
        return False


def listening(process, port):
    return any(
        s.status == "LISTEN" and s.laddr == (LOOPBACK, port) for s in process.net_connections(kind="tcp")
    )


def wait_ready(check, seconds, action):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (OSError, ConnectionError, TimeoutError):
            pass
        time.sleep(0.3)
    raise Attention(action)


def atomic_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value), encoding="utf-8")
    temp.replace(path)


def signal_storage(pid):
    # This helper attaches to the hidden private SeaweedFS console only.
    import ctypes

    kernel = ctypes.windll.kernel32
    kernel.FreeConsole()
    if kernel.AttachConsole(pid):
        kernel.SetConsoleCtrlHandler(None, True)
        kernel.GenerateConsoleCtrlEvent(0, 0)
        time.sleep(0.3)
        kernel.FreeConsole()


class Supervisor:
    def __init__(self, data, portable, mode="local_edit", report=lambda *args: None):
        self.data = data.resolve()
        self.portable = portable
        self.mode = mode
        self.report = report
        self.tools = ROOT / "tools" if portable else ROOT / ".local/tools"
        self.pg = self.tools / "postgres/pgsql/bin"
        self.cluster = self.data / "pgdata"
        self.store = self.data / "seaweed"
        self.config = self.data / ".env" if portable else ROOT / ".env"
        self.run = self.data / "runs" / uuid4().hex
        self.state = self.data / "processes.json"
        self.owned = {}
        self.handles = {}
        self.python = Path(sys.executable).with_name("python.exe")
        self.env = dict(
            os.environ,
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
            VMERGER_ENV_FILE=str(self.config),
            VMERGER_RUN_DIR=str(self.run),
            EDIT_MODE=mode,
            AWS_EC2_METADATA_DISABLED="true",
            NO_PROXY="127.0.0.1,localhost,::1",
        )

    def record(self, key, p):
        self.owned[key] = identity(p)
        atomic_json(self.state, {"run": str(self.run), "services": self.owned})

    def get(self, key):
        record = self.owned.get(key)
        if not record:
            return None
        p = same_process(record)
        if not p:
            return None
        args = record["args"]
        if key == "PostgreSQL":
            # A matching cluster PID file, binary, start time and -D are required for pg_ctl.
            path = self.cluster / "postmaster.pid"
            if not path.exists():
                return None
            fields = path.read_bytes().decode("utf-8", errors="replace").splitlines()
            if (
                not same_executable(p.exe(), self.pg / "postgres.exe")
                or int(fields[0]) != p.pid
                or abs(float(fields[2]) - p.create_time()) > 3
                or "-D" not in args
                or Path(args[args.index("-D") + 1]).resolve() != self.cluster
            ):
                return None
        elif key == "Storage":
            if not same_executable(p.exe(), self.tools / "weed/weed.exe") or f"-dir={self.store}" not in args:
                return None
        elif key in ("API", "Worker"):
            if Path(p.exe()).resolve() not in {
                self.python.resolve(),
                Path(sys._base_executable).with_name("python.exe").resolve(),
            }:
                return None
            if (
                str(self.run) not in args
                or ("scripts.serve" if key == "API" else "vmerger.worker") not in args
            ):
                return None
        else:
            return None
        return p

    def recover(self):
        if not self.state.exists():
            return
        prior = json.loads(self.state.read_text(encoding="utf-8"))
        previous = Path(prior["run"]).resolve()
        if previous.parent != self.data / "runs" or len(previous.name) != 32:
            raise Attention("Check the saved run directory before starting.")
        new = self.run
        self.run = previous
        self.owned = prior["services"]
        self.stop()
        self.run = new

    def setup(self):
        self.data.mkdir(parents=True, exist_ok=True)
        free_space(self.data)
        if (self.cluster / "PG_VERSION").exists() and (
            self.cluster / "PG_VERSION"
        ).read_text().strip() != "18":
            raise Attention("Data requires another PostgreSQL version. Restore the matching app and backup.")
        if self.portable:
            target = self.data / "config/ai.toml"
            target.parent.mkdir(exist_ok=True)
            if not target.exists():
                shutil.copyfile(ROOT / "config/ai.toml", target)
        if (self.cluster / "PG_VERSION").exists() and not self.config.exists():
            raise Attention("Restore the private .env from the same backup as this database.")
        self.values = configure(self.config, self.data)
        for key, value in self.values.items():
            if value is not None and key not in {
                "EDIT_MODE",
                "VMERGER_RUN_DIR",
                "VMERGER_DESKTOP_MODELS",
                "VMERGER_ENV_FILE",
                "PATH",
                "PYTHONPATH",
                "PYTHONHOME",
            }:
                self.env[key] = value
        if len(self.values.get("APP_TOKEN", "")) < 32:
            raise Attention("Set APP_TOKEN in .env to a random key of at least 32 characters.")
        self.origin = self.values["APP_ORIGIN"]
        app = urlparse(self.origin)
        self.dsn = urlparse(self.values["DATABASE_URL"])
        bucket = urlparse(self.values["S3_ENDPOINT"])
        self.api_port = app.port
        self.db_port = self.dsn.port or 5432
        self.s3_port = bucket.port
        if (
            not self.api_port
            or self.origin != f"http://127.0.0.1:{self.api_port}"
            or not self.s3_port
            or bucket.geturl() != f"http://127.0.0.1:{self.s3_port}"
            or self.dsn.hostname != LOOPBACK
            or self.dsn.scheme != "postgresql"
            or self.dsn.query
            or not self.dsn.password
            or not self.dsn.username
            or not self.dsn.path.strip("/")
        ):
            raise Attention(
                "Use loopback IP 127.0.0.1 and explicit local ports in .env for API, S3 and PostgreSQL."
            )
        if self.portable:
            self.env["AI_CONFIG_FILE"] = str(self.data / self.values.get("AI_CONFIG_FILE", "config/ai.toml"))
            self.env["SCRATCH_DIR"] = str(self.run / "scratch")
        ffmpeg = next((self.tools / "ffmpeg").glob("*/bin/ffmpeg.exe"), None)
        for key, exe in (("FFMPEG_BIN", "ffmpeg"), ("FFPROBE_BIN", "ffprobe")):
            value = self.values.get(key, exe)
            if value == exe and ffmpeg:
                value = str(ffmpeg.with_name(exe + ".exe"))
            self.env[key] = value
            try:
                result = subprocess.run(
                    [value, "-version"], capture_output=True, creationflags=HIDDEN, timeout=12
                )
                if result.returncode or not result.stdout.startswith((exe + " version").encode()):
                    raise OSError()
            except (OSError, subprocess.TimeoutExpired):
                raise Attention(f"Check {exe}.exe and {key} in .env.") from None
        self.report("FFmpeg", "Ready")
        for exe in ["pg_ctl.exe", "initdb.exe", "postgres.exe"]:
            if not (self.pg / exe).exists():
                raise Attention(f"Missing PostgreSQL {exe}. Restore the verified tools.")
        if not (self.pg.parent / "lib/vector.dll").exists():
            raise Attention("Missing pgvector for PostgreSQL 18 x64. Restore the verified tools.")
        if not (self.tools / "weed/weed.exe").exists():
            raise Attention("Missing SeaweedFS weed.exe. Restore the verified tools.")

    def postgres_command(self, tool, *args, timeout=90, check=True):
        return subprocess.run(
            [self.pg / (tool + ".exe"), "-D", self.cluster, *args],
            cwd=self.data,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=check,
            timeout=timeout,
            creationflags=HIDDEN,
        )

    def start_database(self):
        import psycopg
        from psycopg import sql

        if not (self.cluster / "PG_VERSION").is_file():
            share = self.pg.parent / "share"
            with (
                tempfile.TemporaryDirectory(dir=self.data) as folder,
                nullcontext() if str(share).isascii() else bootstrap_share() as stage,
            ):
                if stage:
                    share = Path(stage) / "share"
                    shutil.copytree(self.pg.parent / "share", share)
                password = Path(folder) / "password"
                password.write_text(unquote(self.dsn.password), encoding="utf-8")
                self.postgres_command(
                    "initdb",
                    "-L",
                    share,
                    "-U",
                    unquote(self.dsn.username),
                    "--pwfile",
                    password,
                    "--auth=scram-sha-256",
                    "--encoding=UTF8",
                    "--locale=C",
                    timeout=180,
                )
        result = self.postgres_command(
            "pg_ctl",
            "-o",
            f"-h 127.0.0.1 -p {self.db_port} -c log_min_error_statement=panic",
            "-w",
            "-t",
            "50",
            "start",
            check=False,
        )
        if result.returncode:
            raise Attention("PostgreSQL failed to start. Check the cluster, path and port.")
        pid = int((self.cluster / "postmaster.pid").read_bytes().splitlines()[0])
        self.record("PostgreSQL", psutil.Process(pid))
        process = self.get("PostgreSQL")
        if not process or not listening(process, self.db_port):
            raise Attention("PostgreSQL ownership could not be verified.")
        name = unquote(self.dsn.path[1:])
        with psycopg.connect(
            self.values["DATABASE_URL"], dbname="postgres", autocommit=True, connect_timeout=5
        ) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        self.report("PostgreSQL", "Ready")

    def spawn(self, key, args, console=False):
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = subprocess.SW_HIDE
        process = subprocess.Popen(
            args,
            cwd=ROOT,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startupinfo=info,
            creationflags=subprocess.CREATE_NEW_CONSOLE if console else HIDDEN,
        )
        self.handles[key] = process
        p = psutil.Process(process.pid)
        if key in {"API", "Worker"} and self.python.parent.name == "Scripts":
            # venv on Windows uses a forwarding executable. Track the interpreter that owns the socket.
            def interpreter():
                for proc in p.children():
                    try:
                        if (
                            Path(proc.exe()).resolve()
                            == Path(sys._base_executable).with_name("python.exe").resolve()
                            and str(self.run) in proc.cmdline()
                        ):
                            return proc
                    except psutil.NoSuchProcess:
                        continue
                return None

            wait_ready(interpreter, 12, "Python virtual environment did not start.")
            p = interpreter()
        self.record(key, p)

    def start_storage(self):
        self.store.mkdir(exist_ok=True)
        self.spawn(
            "Storage",
            [
                self.tools / "weed/weed.exe",
                "mini",
                f"-dir={self.store}",
                "-ip=127.0.0.1",
                "-ip.bind=127.0.0.1",
                f"-s3.port={self.s3_port}",
                f"-s3.config={self.data / 's3.json'}",
                "-admin.ui=false",
                "-admin.port.legacy=0",
                "-webdav=false",
                "-master.telemetry=false",
                "-s3.port.iceberg=0",
                "-s3.port.lance=0",
                # Reserve room for the bucket and for metadata. No preallocation.
                "-master.volumeSizeLimitMB=4096",
                "-volume.max=64",
            ],
            console=True,
        )

        def ready():
            p = self.get("Storage")
            if not p:
                raise Attention("SeaweedFS stopped. Check storage ports and write access.")
            return listening(p, self.s3_port)

        wait_ready(ready, 60, "SeaweedFS is unavailable. Check storage ports.")
        self.report("Storage", "Ready")

    def ready_api(self):
        process = self.get("API")
        if not process:
            raise Attention("API stopped. Check the Python runtime and .env settings.")
        if not listening(process, self.api_port):
            return False
        with build_opener(ProxyHandler({})).open(self.origin + "/readyz", timeout=3) as response:
            return json.load(response)["status"] == "ready"

    def start(self, native_only=False):
        self.recover()
        self.setup()
        if not native_only and not (ROOT / "web/dist/index.html").exists():
            raise Attention("The web build is missing. Build web/dist or restore the portable application.")
        ports = [
            self.db_port,
            self.s3_port,
            self.s3_port + 10000,
            9333,
            19333,
            9340,
            19340,
            8888,
            18888,
            12535,
            22535,
        ]
        if not native_only:
            ports.append(self.api_port)
        if len(set(ports)) != len(ports):
            raise Attention("Database, storage and API ports must be different.")
        for port in ports:
            free_port(port)
        self.run.mkdir(parents=True)
        if not native_only and self.mode == "local_edit":
            self.env["VMERGER_DESKTOP_MODELS"] = "1"
        (self.run / "scratch").mkdir()
        self.report("PostgreSQL", "Starting")
        self.start_database()
        self.report("Storage", "Starting")
        self.start_storage()
        self.report("API", "Initializing")
        setup = subprocess.run(
            [self.python, "-B", "-m", "vmerger.initialize"],
            env=self.env,
            cwd=ROOT,
            capture_output=True,
            timeout=95,
            creationflags=HIDDEN,
        )
        if setup.returncode:
            raise Attention(
                "Database migration or private bucket setup failed. Check pgvector, S3 and data compatibility."
            )
        if native_only:
            # Expose tool paths to the manual commands without changing custom settings.
            original = self.config.read_text(encoding="utf-8")
            lines = original.splitlines()
            for i, line in enumerate(lines):
                key, _, value = line.partition("=")
                if (key, value) in {("FFMPEG_BIN", "ffmpeg"), ("FFPROBE_BIN", "ffprobe")}:
                    lines[i] = key + "=" + Path(self.env[key]).as_posix()
            if lines != original.splitlines():
                self.config.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return
        self.report("API", "Starting")
        self.spawn("API", [self.python, "-B", "-m", "scripts.serve", str(self.run)])
        wait_ready(self.ready_api, 75, "API readiness timed out. Check PostgreSQL and S3.")
        self.report("API", "Ready")
        self.report("Worker", "Starting")
        self.spawn("Worker", [self.python, "-B", "-m", "vmerger.worker", "--control", str(self.run)])
        wait_ready(
            lambda: (self.run / "worker.ready").is_file() and self.get("Worker"),
            60,
            "Worker did not enter the queue loop. Check the database.",
        )
        self.report("Worker", "Ready")
        self.report("AI", "Off · Local edit" if self.mode == "local_edit" else "Configured")

    def healthy(self):
        for key in ("PostgreSQL", "Storage", "API", "Worker"):
            if not self.get(key):
                return key
        beat = self.run / "worker.ready"
        if not beat.exists() or time.time() - beat.stat().st_mtime > 15:
            return "Worker"
        return None

    def stop(self, cancel=False):
        if self.run.is_dir():
            (self.run / "drain").touch()
            if cancel:
                (self.run / "cancel").touch()
        for key in ("Worker", "API", "Storage", "PostgreSQL"):
            p = self.get(key)
            if not p:
                continue
            self.report(key, "Stopping")
            if key == "API":
                (self.run / "stop-api").touch()
            elif key == "Storage":
                subprocess.run(
                    [self.python, "-B", "-m", "scripts.native", str(p.pid)],
                    cwd=ROOT,
                    creationflags=HIDDEN,
                    timeout=10,
                )
            elif key == "PostgreSQL":
                self.postgres_command("pg_ctl", "-w", "-t", "45", "stop", "-m", "fast")
            try:
                p.wait(timeout=(20 if cancel else None) if key == "Worker" else 22)
            except psutil.TimeoutExpired:
                if key == "PostgreSQL" or not self.get(key):
                    raise Attention(f"Could not safely stop {key}. Check the data folder.")
                p.terminate()
                p.wait(8)
            self.report(key, "Stopped")
        if self.owned:
            self.owned.clear()
            self.state.unlink(missing_ok=True)
        if self.run.parent == self.data / "runs" and self.run.exists():
            shutil.rmtree(self.run)
        self.handles.clear()


if __name__ == "__main__":
    signal_storage(int(sys.argv[1]))
