"""Create private local settings. Importing the module never touches the filesystem."""

import json
import secrets
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]


def configure(env_file=ROOT / ".env", data=ROOT / ".local"):
    data.mkdir(parents=True, exist_ok=True)
    if not env_file.exists():
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        password = secrets.token_urlsafe(24)
        text = text.replace("vmerger:change-me@", f"vmerger:{password}@").replace(
            ":5432/vmerger", ":55432/vmerger"
        )
        text = text.replace("S3_SECRET_KEY=change-me", "S3_SECRET_KEY=" + secrets.token_urlsafe(32))
        text = text.replace("APP_TOKEN=\n", "APP_TOKEN=" + secrets.token_urlsafe(32) + "\n")
        with env_file.open("x", encoding="utf-8") as file:
            file.write(text + "\nPOSTGRES_PASSWORD=" + password + "\n")
    try:
        from dotenv import dotenv_values
    except ImportError:
        # Docker setup may run before Python application packages exist.
        values = dict(
            line.split("=", 1)
            for line in env_file.read_text(encoding="utf-8").splitlines()
            if "=" in line and not line.startswith("#")
        )
    else:
        values = dotenv_values(env_file)
    if not values.get("POSTGRES_PASSWORD"):
        with env_file.open("a", encoding="utf-8") as stream:
            stream.write("\nPOSTGRES_PASSWORD=" + unquote(urlparse(values["DATABASE_URL"]).password) + "\n")
    identity = {
        "name": "vmerger",
        "credentials": [{"accessKey": values["S3_ACCESS_KEY"], "secretKey": values["S3_SECRET_KEY"]}],
        "actions": ["Admin", "Read", "Write"],
    }
    private = data / "s3.json"
    if not private.exists():
        private.write_text(json.dumps({"identities": [identity]}), encoding="utf-8")
    elif not any(
        identity["credentials"][0] in item.get("credentials", [])
        for item in json.loads(private.read_text(encoding="utf-8")).get("identities", [])
    ):
        raise RuntimeError(
            "The S3 credentials in .env and s3.json differ. Restore the matching configuration."
        )
    (data / "metrics-token").write_text(values["APP_TOKEN"], encoding="utf-8")
    return values


if __name__ == "__main__":
    configure()
    print("Private configuration is ready in .env and .local/. Keep both out of Git.")
