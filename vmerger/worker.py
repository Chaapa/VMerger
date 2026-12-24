import argparse
import json
import threading
import time
from pathlib import Path

from . import jobs
from .pipeline import process


def run_once(queues=("io", "ai", "render"), control=None):
    job = jobs.claim(queues)
    if not job:
        return False
    started = time.monotonic()
    stop = threading.Event()
    if control:

        def monitor():
            from .db import connect

            while not stop.wait(0.5):
                if (control / "cancel").exists():
                    with connect() as conn:
                        conn.execute(
                            "UPDATE jobs SET cancel_requested=true WHERE id=%s AND lease_token=%s",
                            (job["id"], job["lease_token"]),
                        )
                    return
                (control / "worker.ready").touch()

        (control / "busy").touch()
        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
    try:
        process(job)
        print(
            json.dumps({"event": "job_completed", "job_id": str(job["id"]), "kind": job["kind"]}), flush=True
        )
    except Exception as error:
        # Provider bodies, media names and prompts must not enter telemetry.
        jobs.fail(job, error, retry=isinstance(error, (ConnectionError, TimeoutError)))
        print(
            json.dumps(
                {
                    "event": "job_failed",
                    "job_id": str(job["id"]),
                    "kind": job["kind"],
                    "error_type": type(error).__name__,
                }
            ),
            flush=True,
        )
    finally:
        if control:
            stop.set()
            watcher.join(timeout=6)
            (control / "busy").unlink(missing_ok=True)
        jobs.observe(job, "system", "processing_seconds", time.monotonic() - started)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--queues", default="io,ai,render")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--control", type=Path)
    args = parser.parse_args()
    control = args.control
    while not control or not (control / "drain").exists():
        busy = run_once(tuple(args.queues.split(",")), control)
        if control:
            (control / "worker.ready").touch()
        if args.once:
            return
        if not busy:
            time.sleep(1)


if __name__ == "__main__":
    main()
