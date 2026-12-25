"""Optional Whisper and Qwen setup for a single native Windows session."""

import shutil
from threading import Event, Lock, Thread

from fastapi import HTTPException

from . import offline_runtime
from .config import settings
from .db import connect


class LocalModels:
    def __init__(self):
        self.lock = Lock()
        self.cancel = Event()
        self.worker = None
        self.running = False
        self.percent = 0
        self.error = ""

    def shutdown(self):
        # Give the downloader time to close the file and clean its staging directory.
        with self.lock:
            worker = self.worker
            self.cancel.set()
        if worker:
            worker.join(timeout=10)

    def _install(self, run, folder):
        def progress(done, total):
            if self.cancel.is_set() or (run / "drain").exists():
                raise InterruptedError
            with self.lock:
                self.percent = 100 * done // total

        error = ""
        try:
            from scripts.install_local_ai import install

            install(folder, progress)
            if not offline_runtime.ready(folder):
                raise ValueError("Incomplete installation")
        except InterruptedError:
            pass
        except PermissionError:
            error = "VMerger cannot write to the model folder. Check folder permissions and try again."
        except ValueError:
            error = "Model file verification failed. Retry to download the missing or damaged files."
        except Exception:
            # Do not expose paths or signed download URLs in API responses.
            error = "Download interrupted. Check your connection and free space, then retry."
        finally:
            with self.lock:
                self.running = False
                self.error = error

    def request(self, action=None):
        cfg = settings()
        run = cfg.desktop_run
        if run is None or not run.is_dir():
            raise HTTPException(404, "On-device setup is available in the Windows desktop app.")
        folder = cfg.local_models_dir
        with self.lock:
            installed = not self.running and offline_runtime.ready(folder)
            if action == "install" and not installed and not self.running:
                if cfg.on_device:
                    raise HTTPException(409, "Switch to standard editing before repairing the models.")
                try:
                    folder.mkdir(parents=True, exist_ok=True)
                    free = shutil.disk_usage(folder).free
                except OSError:
                    raise HTTPException(
                        409, "Check write access to the model folder and try again."
                    ) from None
                if free < 6 * 1024**3:
                    raise HTTPException(409, "Free at least 6 GB on the model drive and retry.")
                self.percent = 0
                self.error = ""
                self.cancel.clear()
                worker = Thread(target=self._install, args=(run, folder), daemon=True)
                worker.start()
                self.worker = worker
                self.running = True
            elif action == "cancel" and self.running:
                self.cancel.set()
            elif action in {"enable", "disable"}:
                enable = action == "enable"
                if enable and not installed:
                    raise HTTPException(409, "Download Whisper and Qwen first.")
                if enable != cfg.on_device:
                    self._switch(run, enable)
            return {
                "installed": installed,
                "enabled": cfg.on_device,
                "running": self.running,
                "cancelling": self.running and self.cancel.is_set(),
                "percent": self.percent,
                "error": self.error,
            }

    @staticmethod
    def _switch(run, enable):
        # The API and worker share this per-launch directory. Leave in-flight renders alone.
        with connect() as conn:
            pending = conn.execute(
                """SELECT 1 FROM jobs WHERE queue='render' AND
                   (status='running' OR (status='queued' AND
                   (%s OR input->>'on_device' IS DISTINCT FROM 'true'))) LIMIT 1""",
                (not enable,),
            ).fetchone()
            if pending or (run / "busy").exists():
                raise HTTPException(409, "Wait for the current edit to finish, then switch modes.")
            marker = run / "on-device"
            if enable:
                marker.touch()
            else:
                marker.unlink(missing_ok=True)


models = LocalModels()
