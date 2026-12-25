# Testing

The test suite separates deterministic provider fixtures from real service integration. Provider fixtures check orchestration and API contracts; they do not measure the editing quality of live models.

## Fast checks

Use Python 3.12 in a virtual environment. For the editor tests, CI uses Node.js 22 and pnpm 11.25.0. Run the commands from the repository root.

```sh
python -m pip install -r requirements.lock
python scripts/configure.py
python -m pytest
ruff check vmerger migrations tests
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
pnpm --dir web run test
```

`configure.py` creates the local settings required by the tests; it preserves an existing `.env`. By default, pytest skips tests marked `integration`. The remaining tests cover plan constraints, normalized vectors, provider configuration, structured responses and failure/fallback handling.

## Camera footage

With FFmpeg and ffprobe configured, `tests/test_camera_media.py` generates interlaced MTS and MOV files. It checks the video frame count, the start of each stream, and removal of MOV timecode and comments from previews and cuts. These checks use the local renderer without a database or AI provider.

To repeat the two-cut check with your own footage, set `VMERGER_CAMERA_FIXTURE` to an absolute path to a local recording at least four seconds long and within the configured media limits. Run `python -m pytest -q tests/test_camera_media.py`. The real-footage case is skipped when the variable is unset. Pytest can retain temporary MP4s, so use a private temporary directory and keep it outside version control.

## Automatic montage

The [editing recipe](montage.md) describes the three presets. Run `python -m pytest tests/test_montage.py` for the offline selection rules and add `--integration` with the services below to exercise the media and publication paths. The synthetic long project uses 84 sources. Tests check source order, unique ranges, style pacing, whole spoken exchanges, the last shot, short remainders, rights, beat timing and crossfades. The integration cases check both exports, metadata privacy, cached measurements and a revision that leaves the previous version intact. The director, music, editor and reviewer fixture in `tests/test_integration.py` uses scripted answers.

The browser scenario in `web/e2e/cuts.spec.ts` selects three styles, makes a nine-second movie, checks downloads and creates V2. By default it uses location audio. Set `TEST_MUSIC_SHELF=1` only with a prepared local test library containing Sunshine to exercise the saved playlist path.

## Service integration

Use a separate checkout with [Docker](first-run.md#docker-on-windows-macos-or-linux) or the [native Windows setup](local-setup.md). Stop any other instance first. For tests running on the host, the following Compose override exposes PostgreSQL and S3 on loopback.

```sh
python scripts/configure.py
docker compose -f compose.yaml -f deploy/compose.ci.yaml up --build -d api worker
python -m pytest --integration --cov=vmerger --cov-report=json:.local/coverage.json
python scripts/check_coverage.py
```

The test runner must have FFmpeg and ffprobe on PATH, or `FFMPEG_BIN` and `FFPROBE_BIN` configured. Use an isolated test deployment. Tests create a separate PostgreSQL schema, apply Alembic migrations and clean up their own schema and S3 objects.

The integration suite exercises:

- Authentication, project boundaries and byte-range playback.
- Upload validation, stored-byte verification, deduplication and music rights.
- Rendering generated fixture clips with and without audio through real FFmpeg.
- Concurrent claims, expired leases, cancellation and stale-version publication.
- Embedding profile changes, reindex deduplication and preservation of old profiles.
- Provider audit records, including a failed primary followed by a successful backup.

No paid provider call is required by this suite.

## Browser smoke test

With the API running and live AI credentials disabled:

```sh
pnpm --dir web exec playwright install chromium
pnpm --dir web exec playwright test
```

The suite creates projects in the running workspace. Use an isolated test instance. The smoke case checks authentication, metrics, themes and mobile layout. The editing cases exercise the sample and three generated sources with mixed orientations, including silence. Both play and download V1 and V2. The [model picker tests](../web/e2e/models.spec.ts) simulate provider sign-in. They do not verify a live subscription or billing. On Windows set `PLAYWRIGHT_CHANNEL=chrome` and use one worker to avoid file contention. The upload case needs FFmpeg on `PATH` or in `FFMPEG_BIN`. Set `RECORD_SAMPLE=1` to retain the sample screen capture locally. Avoid recordings on personal projects.

## Windows archive

[Windows validation results](windows-validation.md) cover historical portable builds. The [GitHub download](first-run.md) is a source checkout.

Run the [native packaging and verification commands](local-setup.md). The ZIP check uses its own fresh database, bucket, credentials and data directory. It exercises restart, forced worker loss, cancellation and port ownership. The Python suite checks reused PID metadata, low disk space, interrupted downloads, scoped edits, stale parents and permission checks. The ZIP test result is a machine-local report, separate from the Python coverage data.

The sample regression decodes both MP4s. It checks 1280 × 720 H.264 at 30 fps and AAC, an eight-second duration within 0.25 s, RGB values within 10 levels at clip midpoints and zero-crossing frequency within 6 Hz, including a silent interval. For the first five seconds, the maximum difference between spatially averaged RGB channels per frame is 5. The root mean square difference of 8 kHz mono signed 16-bit audio must be below 40. These tolerances apply to the generated colour bars and tones only.

## CI and coverage

The [Verify workflow](../.github/workflows/ci.yml) builds the Linux Compose stack and runs Python integration tests in the application container, frontend checks, browser smoke tests and monitoring checks. It uploads coverage and browser artifacts as `validation-evidence`.

The workflow enforces at least 85% combined coverage. [`check_coverage.py`](../scripts/check_coverage.py) separately enforces 80% statement / 75% branch coverage overall and 90% statement / 80% branch coverage for contracts and jobs. These are different measures; a single combined percentage does not establish either component.

## Verification history

[Current checks on main](https://github.com/Chaapa/VMerger/actions/workflows/ci.yml) report tests and coverage per commit. The [earlier Windows report](https://github.com/Chaapa/VMerger/blob/d0f337da1c82bde9c5d5444b262b19521953608f/docs/local-validation.md) documents the original native integration setup.

## Evaluation still needed

Use permitted footage and explicitly selected live providers to evaluate scene accuracy, pacing, music fit and whether revisions follow the request. Keep provider judgments separate from human ratings and hard validation. Record model/configuration versions and count independent source projects when comparing results.

Live-model quality, retrieval recall on a labeled dataset, load limits and backup restoration times remain unmeasured. Operational metrics and their limits are documented in [operations](operations.md).
