"""Run Uvicorn with an explicit per-launch shutdown signal."""

import os
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import uvicorn

from vmerger.config import settings


def main():
    run = Path(os.environ["VMERGER_RUN_DIR"])
    server = uvicorn.Server(
        uvicorn.Config(
            "vmerger.api:app",
            host="127.0.0.1",
            port=urlparse(settings().app_origin).port,
            access_log=False,
            log_config=None,
            timeout_graceful_shutdown=15,
        )
    )

    def watch():
        while not (run / "stop-api").exists():
            time.sleep(0.25)
        from vmerger.local_models import models

        models.shutdown()
        server.should_exit = True

    threading.Thread(target=watch, daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
