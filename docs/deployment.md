# Deploying on your server or NAS

VMerger supports one owner. The server needs Docker Compose. PostgreSQL keeps its database on local disk, while SeaweedFS can use server or NAS storage. For an editor on your own computer, follow the [desktop setup guide](first-run.md).

## First launch

From the repository root, run `python3 scripts/configure.py` to create the private configuration. To store media outside the checkout, set `MEDIA_ROOT` in `.env` to an existing directory accessible to SeaweedFS, such as `/srv/vmerger/media`. PostgreSQL uses a separate Docker volume. Local editing works without provider credentials.

```sh
docker compose config --quiet
docker compose up --build -d api worker
docker compose ps
```

Once `curl -f http://127.0.0.1:8000/readyz` succeeds, open `http://127.0.0.1:8000` and sign in with `APP_TOKEN` from the generated `.env`. For remote access through SSH, run `ssh -L 8000:127.0.0.1:8000 user@server` on your computer first.

For optional analysis and chat, set `EDIT_MODE` to `local_ai` or `cloud_ai` in `.env`, choose routes in [`config/ai.toml`](../config/ai.toml) and supply the credentials referenced by those routes. In `cloud_ai`, new uploads can trigger billable inference automatically. Review [provider settings](providers.md#advanced-routes) before recreating the services with `docker compose up -d --force-recreate api worker`.

Database, S3, filer and master do not publish host ports. API binds to loopback by default. Services trust one another within the Docker network; do not attach unrelated containers.

The [self-hosting guide](self-hosted-llm.md) covers vLLM on your GPU or Vast.ai, native/Docker SSH tunnels and backup routes. Backups must already be running: the base Compose setup does not rent or release GPUs.

## HTTPS

Point the domain's DNS at the server, set DOMAIN in `.env`, expose ports 80/443 and run:

```sh
docker compose -f compose.yaml -f deploy/compose.server.yaml up --build -d
```

Caddy obtains a certificate. The API uses Secure cookies and requires the exact HTTPS Origin. Correct the domain/proxy configuration rather than disabling Origin validation.

## Scaling

```sh
docker compose up -d --scale worker=2
```

API memory is not the sole state store. Workers claim PostgreSQL jobs. Separate pools can run `python -m vmerger.worker --queues ai` and `--queues render`. Measure memory, CPU, scratch and S3 throughput before increasing FFmpeg concurrency. SeaweedFS mini is currently single-node without replication. Distributed SeaweedFS/S3 can replace it behind the same application interface.

## Monitoring

Run `docker compose --profile monitoring up -d`. Grafana and Prometheus remain on loopback. Grafana provisions **VMerger · Operations**; Prometheus checks API unavailability, queues older than ten minutes and provider failures. Alertmanager/outbound notifications are not configured. The application's Quality tab shows per-story observations. UUIDs and filenames are not metric labels.

## Backup and restore

For a simple consistent alpha backup, stop API/worker with `docker compose stop api worker`, create a custom-format `pg_dump` from the database container and snapshot/copy **all of MEDIA_ROOT**, including filer metadata. Restart services afterward. SeaweedFS volume files without metadata are not a complete backup. Keep an encrypted copy off-server and preserve secrets and code version separately.

Test restoration on an empty independent installation: restore the dump and complete SeaweedFS directory, start the same code version, check readiness/sign-in, read sources, verify hashes, play old versions and produce a new render. Apply later migrations afterward. **RPO/RTO are unmeasured**. Record them during a restore exercise on your deployment.

## Updates and maintenance

Stop API/worker, back up, fetch the new commit, rebuild, run init and restart services. Workers do not run migrations concurrently. There is no automatic destructive downgrade; recover using a verified backup.

`docker compose run --rm api python -m vmerger.cleanup` deletes only failed objects unreferenced by assets/renders/derivatives. Objects left writing after crashes need investigation. Full project deletion/retention is not implemented; address this before sustained multi-user operation.
