# VMerger

**VMerger turns a folder of videos into an editable film.** Choose a style and duration for the first cut. Lock the opening, replace individual shots and compare saved versions. Studio 5.5 is in testing. The walkthrough and measurements below use Studio 5.3.

**[Download source ZIP](https://github.com/Chaapa/VMerger/archive/refs/heads/main.zip)** · **[First run](docs/first-run.md)** · **[Запуск с нуля](docs/first-run-ru.md)** · [Editing results](experiments/results-5.3.md) · [Architecture](docs/architecture.md) · [Testing](docs/testing.md)

## Try it from GitHub

Extract the ZIP to a new folder or clone the repository. Open a terminal in the folder containing `compose.yaml` if you use Docker.

```sh
git clone --depth 1 https://github.com/Chaapa/VMerger.git VMerger-test
cd VMerger-test
```

| Platform | Prerequisites | First launch |
|---|---|---|
| [Windows 11 x64](docs/first-run.md#windows-11-x64-without-docker) | Python 3.12 x64 with Tk and Visual Studio C++ Build Tools | Open **Start VMerger.cmd**. Accept setup, then choose **Edit locally → Start editing**. |
| [Windows with Docker](docs/first-run.md#docker-on-windows-macos-or-linux) | Python 3.10+ and Docker Compose | `py -3 scripts/desktop.py --build` |
| [macOS or Linux](docs/first-run.md#docker-on-windows-macos-or-linux) | Python 3.10+ and Docker Compose | `python3 scripts/desktop.py --build` |

Select **Try sample → Create cut**. A successful export gives you an eight-second film and a **Download V1** button. No footage, model downloads or AI account are needed for the sample. The [first-run guide](docs/first-run.md) covers an isolated Docker project, checking a second cut and reopening your work.

## Seoul & Jeju

[![Watch the Seoul and Jeju demo. VMerger title over the Seoul skyline at sunset.](docs/images/seoul-jeju.jpg)](docs/demo/seoul-jeju-en.mp4?raw=true)

**[Watch the English demo](docs/demo/seoul-jeju-en.mp4?raw=true)** · 1:24 · MP4 · 1080p60 · 19 MB

The brief called for the sea, the palace and a sunset over Seoul. The first cut missed the coast. At **0:36** I lock the opening and swap two shots. The finished 24-second film starts at **1:00**.

[Compare the two cuts](docs/korea-demo.md) · [Try it with sample footage](#try-a-protected-edit)

## What’s new in the 5.5 preview

- **Open your editor in one click.** Launch in a separate window or a browser tab with automatic local sign-in.
- **Resume a project.** The home screen shows the last project and its footage length. Retry a failed local montage with the same settings.
- **Choose an AI model without restarting.** Open **AI models** from the project library or timeline. Use an eligible ChatGPT account, connect through OpenRouter or enter a provider API key. Approve what leaves your device, then review the proposed shots before applying them. See [account sign-in and API keys](docs/providers.md#cloud-drafts).

## What changed in 5.3

- **Import and progress.** Pick videos when creating a project. The job view estimates time remaining once enough progress has been observed. Analysis and rendering have separate estimates.
- **Dialogue and reactions.** A final pass on new directed cuts with full review can restore missing speech, let a reaction play out or move a repeated view. It borrows time from unprotected scenery to keep the duration fixed. Recognition can still miss a punchline or a request to stop filming. Review the export before sharing.
- **One-shot revisions.** Choose **Shot → Unused footage → Swap shot** to replace picture and sound at the same length. On eligible dialogue clips, **Add cutaway** preserves the original voice. **Undo swap** reverts the latest replacement before export.

## What the camera tests showed

We compared automatic cuts from 96 recordings, just over two hours of source material. Each version produced two ten-minute films and two one-minute films. All eight exports passed full decoding and timing checks.

| Before manual edits | Studio 5.2 | Studio 5.3 |
|---|---:|---:|
| Joins flagged inside speech | 28 / 178 | 21 / 176 |
| Speech retained by transcript timing | 900.10 s | 927.02 s |
| Sustained near-black footage | 4.0 s | 0 s |
| Shots longer than 12 seconds | 22 | 23 |

The trip to Japan accounts for five of the seven fewer speech alerts. Neither Korean sample had fewer alerts. In the extra Korean sequence the files were byte-for-byte identical. The system can still cut off a joke when speech runs across transcript boundaries. Blind viewer scores are pending.

[Results and limitations](experiments/results-5.3.md) · [Measurements in JSON](experiments/results-5.3.json) · [Run a blind comparison](experiments/release-ru.md)

## Run locally

On Windows 11 x64, [source setup](docs/local-setup.md#source-checkout) downloads the native tools, Node.js and pnpm into the checkout. Executables, databases, private configuration and original camera files are excluded from the repository.

Select **Edit locally** and press **Start editing**. **Open editor** launches a separate Edge or Chrome window when available. **Open in browser** opens a regular tab. Both sign you in with a one-time ticket. Use **Service details** for diagnostics.

On macOS or Linux, install Python 3 and Docker Compose, then run `python3 scripts/desktop.py --build` from the checkout. The launcher starts the local services and opens the same editor. Use `--browser` for a tab, `--cloud-drafts` for optional connected editing and `--stop` to stop the services. The [cross-platform guide](docs/desktop.md) covers prerequisites and testing status. The bundled offline model installers currently target Windows.

1. Select **New project → Choose videos**. Set a project title and confirm. You can also add recordings later from **Add videos**.
2. Open **Timeline → Auto montage**. Choose **Friends on tour** for a travel diary, **Highlights** for a brisk reel or **Cinematic** for longer scenic shots. For on-device inference, install Whisper and Qwen and start in **On-device AI**. See the [editing guide in Russian](docs/montage.md) for setup, credits and privacy review.
3. Check the draft, then use **Create cut** to save manual changes. Each saved version has an MP4 download. A failed edit leaves the previous export available.
4. Choose **Stop** in the launcher. Wait for the active job or cancel it. Back up the full private data directory while stopped.

[Desktop launchers](docs/desktop.md) · [Windows archive checks](docs/windows-validation.md)

### Try a protected edit

In **Local edit**, open **Try sample** and export V1. Lock the first five seconds, replace shot 3 with the yellow clip and export V2. Switch between the two versions to check that the opening stays the same. Once the tools are installed, the sample works offline without AI models or Docker.

![A draft revision with the first two shots locked and one available to swap](docs/images/timeline-5.3.png)

[Watch the 19-second sample recording](docs/images/local-edit.mp4) from an earlier build.

## Windows measurements for Studio 5.3

One [isolated launch](docs/windows-validation.md) of the private ZIP on Windows 11 x64 build 26200, 21 December 2026. The headless launcher used a fresh data folder and paths with Cyrillic and spaces. Another montage was running. These measurements describe this development PC. An independent clean machine and Windows 10 remain untested.

| Measurement | Observed |
|---|---:|
| ZIP size | 215,381,372 bytes |
| First launch to API and worker readiness | 44.80 s |
| Restart to readiness | 26.38 s |
| Summed idle process working sets, including shared pages | 462.5 MiB |
| V1 / V2 submission to observed publication | 7.52 / 8.00 s |

The prefix check compares source ranges, order, effects and soundtrack before queuing. Enter the opening length in seconds. The interface rounds the lock up to a clip boundary and shows the protected duration. On an edited draft, click a segment to check up to three seconds on each side of the join with camera audio. A saved segment jumps to its time in that version. The sample regression compares decoded video and audio on synthetic footage.

## Processing boundaries

**Local edit** permits the render queue only. Uploads do not trigger inference. Existing AI jobs stay deferred, semantic search and embedding rebuilds stay disabled, and native SeaweedFS telemetry is off. Originals, versions and exports persist together in local PostgreSQL and S3-compatible storage.

**Local AI** accepts compatible providers on literal loopback IPs, including every fallback. **Cloud AI** requires a separate launcher choice and confirmation. It can transfer video proxies with sound or sampled frames, prompts, descriptions and music metadata to the selected providers. Inference may cost money. A configured route alone does not establish model capability. See [provider routing](docs/providers.md) and the [26-task evaluation protocol](experiments/README.md).

## System overview

```mermaid
flowchart TB
    UI["React workspace<br/>Stories · chat · player"] --> API["FastAPI<br/>Owner session + project scope"]
    API <--> DB[("PostgreSQL + pgvector<br/>Scenes · versions · job queue")]
    API <--> S3[("Private S3<br/>Sources + finished films")]
    W["Workers<br/>Leases + publication checks"] <--> DB
    W <--> S3
    W --> AI["AI providers<br/>Model routes per role"]
    W --> F["FFmpeg<br/>Render + full decode check"]

    classDef app fill:#e8f3ec,stroke:#4c7a60,color:#183d2b
    classDef data fill:#f7f1df,stroke:#9a824d,color:#4a3d20
    classDef compute fill:#edf0f8,stroke:#687caa,color:#283a61
    class UI,API,W app
    class DB,S3 data
    class AI,F compute
```

Original media lives in your S3 storage. For inference on your own endpoints, see [self-hosted inference](docs/self-hosted-llm.md).

## Optional Docker deployment

Use the [desktop launcher](docs/desktop.md) for automatic sign-in. For a manually managed deployment, generate configuration and run the services from the checkout.

```sh
python3 scripts/configure.py
docker compose up --build -d api worker
```

Open **http://127.0.0.1:8000** and sign in with `APP_TOKEN` from the generated `.env`. Set `MEDIA_ROOT` in `.env` before starting to choose where SeaweedFS stores media. PostgreSQL uses a separate Docker volume.

For optional AI analysis and chat, set EDIT_MODE to local_ai or cloud_ai in .env, choose models in [`config/ai.toml`](config/ai.toml), add the referenced credentials to `.env`, then recreate the application services:

```sh
docker compose up -d --force-recreate api worker
```

Manual editing works without AI credentials. When cloud mode is enabled, new uploads may trigger billable inference automatically. [Provider setup](docs/providers.md) explains cloud and self-hosted routes.

### Find music for a cut

Open **Sources → Add music** and enter a style such as `корейский рэп`, `trap` or `jazz`. **Local picks** searches a small built-in collection of references. **Search online** also sends a single genre tag to [Openverse](https://api.openverse.org/v1/) and [ccMixter](https://ccmixter.org/query-api). The button works without an AI account. No camera footage, project details, free-form query or chat text go to those catalogs.

Open a track on its source page and check the recording, license and credit requirements. Download it from the source if appropriate. **I checked the rights · Fill note** copies the reference into the rights field. Confirm that it matches your file, then choose the audio and select it on the timeline. Include the required credit in the video or its description. A catalog result by itself cannot be rendered.

The [music role](docs/providers.md#music-search) can suggest tracks when the library lacks a match. To search from the project directory without starting the app, run `python -m vmerger.music_search "корейский рэп" --online`. Omit `--online` for local references only.

Using Windows without Docker? See [native setup](docs/local-setup.md). For a remote server, see [deployment](docs/deployment.md).

## Optional AI workflow

1. Create a project and upload your clips.
2. Analyze sources to build a searchable scene catalog.
3. Describe a film in chat. Director, music, editor and reviewer roles produce a structured plan.
4. The application validates source IDs, time ranges, duration, music rights and supported effects.
5. FFmpeg renders the plan, decodes the output and verifies the stored bytes before publication.
6. Request a change in chat. Each edit creates a new version; earlier versions remain available.

Music comes from tracks you import with confirmed usage rights. Supported effects are `none`, `warm`, `monochrome` and `fade`.

<details>
<summary>Inside the agent workflow</summary>

```mermaid
flowchart TB
    V["Uploaded clips"] --> A["Analyst<br/>Scenes + source times"]
    A --> C[("Scene catalog + embeddings")]
    C --> D["Director<br/>Group events into stories"]
    U["Brief or chat revision"] --> D
    D --> M["Music<br/>Choose a track or no music"]
    L[("Imported music<br/>Confirmed usage rights")] --> M
    M --> E["Editor<br/>Cuts · pacing · allowed effects"]
    E --> B{"Deterministic<br/>validation"}
    B -->|valid| Q["Reviewer<br/>Source support + user constraints"]
    B -->|invalid| X["Attempt stops<br/>Revise input or configuration"]
    Q -->|rejected| X
    Q -->|approved| P["Immutable JSON plan"]
    P --> F["Render job<br/>FFmpeg + decode + verified upload"]
    F --> O["Publish version<br/>Valid lease + unchanged parent"]

    classDef agent fill:#e8f3ec,stroke:#4c7a60,color:#183d2b
    classDef data fill:#f7f1df,stroke:#9a824d,color:#4a3d20
    classDef check fill:#edf0f8,stroke:#687caa,color:#283a61
    classDef stop fill:#faeaea,stroke:#ad6060,color:#6b2929
    class A,D,M,E,Q agent
    class V,C,U,L,P data
    class B,F,O check
    class X stop
```

The default pipeline stops on rejection. AI_CORRECTION=true allows one additional editing attempt per planning job for a specific violation. The new proposal must pass all hard checks and review again.

</details>

**Stack:** Python 3.12 · FastAPI · PostgreSQL + pgvector · SeaweedFS · FFmpeg · React + TypeScript · Docker Compose.

See [architecture and code map](docs/architecture.md) for the implementation and its tradeoffs.

## Development and verification

```sh
python -m venv .venv
# Activate the environment for your shell.
python -m pip install -r requirements.lock
python scripts/configure.py
python -m pytest
pnpm --dir web install --frozen-lockfile
pnpm --dir web run build
pnpm --dir web run test
```

The default Python suite skips service integration tests. [Testing](docs/testing.md) covers PostgreSQL/S3/FFmpeg integration, browser checks and CI. [Operations](docs/operations.md) explains the measurements in the UI and Prometheus.

## Current limits

Each workspace has a single owner. Defaults allow 128 sources per project, 1,024 MiB and 10 minutes per source and up to 15 minutes per story. Chat planning accepts 300 scenes and six stories per request. Automatic montage builds one film and shortlists up to 240 observations for the model. Uploads pass through the API and restart from the beginning after an interruption.

H.264/AAC MP4 exports support up to 300 clips of at least 0.25 seconds each. The classic editor exports 720p30. Automatic montage also supports 1080p50, an optional 480p25 phone copy and up to six licensed tracks. Uploaded music requires a rights note. FFmpeg may reject unsupported or corrupt media. Blind ratings and independent clean-machine verification are still pending. The bundled Windows runtime is for private testing. See the [distribution notes](README-Windows.md) before sharing binaries.

## Documentation

- [Architecture and code map](docs/architecture.md)
- [Provider configuration](docs/providers.md) and [self-hosted inference](docs/self-hosted-llm.md)
- [Server deployment](docs/deployment.md) and [native Windows setup](docs/local-setup.md)
- [Testing](docs/testing.md) and [operations](docs/operations.md)

## License

[MIT](LICENSE). Dependencies, model weights and imported media retain their own licenses.
