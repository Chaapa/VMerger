# Architecture

VMerger runs one workspace per owner. The React editor talks to FastAPI. PostgreSQL holds plans, jobs and version history. SeaweedFS stores source files and exports through its S3 API. Workers use temporary files while they calculate cuts and render video.

```mermaid
flowchart TB
    UI["React workspace"] -->|session + project requests| API["FastAPI"]
    API <--> DB[("PostgreSQL + pgvector<br/>State · leases · observations")]
    API <--> S3[("Private S3<br/>Originals + finished films")]
    W["Workers<br/>AI and render queues"] <--> DB
    W <--> S3
    API --> D["Cloud drafts<br/>User-approved requests"]
    W --> R["AI router<br/>Provider + model per role"]
    C["config/ai.toml<br/>+ secret environment variables"] --> R
    R --> G["Gemini adapter"]
    R --> O["OpenAI-compatible adapter<br/>Hosted or self-hosted endpoint"]
    W --> F["FFmpeg<br/>Disposable local scratch files"]
    P["Prometheus"] -->|authenticated scrape| API
    GR["Grafana"] -->|queries| P

    classDef app fill:#e8f3ec,stroke:#4c7a60,color:#183d2b
    classDef data fill:#f7f1df,stroke:#9a824d,color:#4a3d20
    classDef compute fill:#edf0f8,stroke:#687caa,color:#283a61
    class UI,API,W,P,GR app
    class DB,S3,C data
    class R,G,O,F compute
```

[Agent workflow](#agent-workflow) · [Version lifecycle](#version-lifecycle) · [Jobs and concurrency](#jobs-and-concurrent-edits) · [Data model](#data-and-search)

## Code map

| Component | Responsibility |
|---|---|
| [`api.py`](../vmerger/api.py) | Sessions, project ownership, uploads, chat, search and byte-range playback |
| [`edits.py`](../vmerger/edits.py) | Protected openings, parent version checks and saving a new cut |
| [`accounts.py`](../vmerger/accounts.py), [`drafts.py`](../vmerger/drafts.py) | Browser connections and on-demand shot suggestions |
| [`local_models.py`](../vmerger/local_models.py), [`install_local_ai.py`](../scripts/install_local_ai.py) | Optional native model downloads, file checks and activation |
| [`offline_ai.py`](../vmerger/offline_ai.py), [`continuity.py`](../vmerger/continuity.py) | On-device scene selection, speech boundaries and dialogue continuity |
| [`pipeline.py`](../vmerger/pipeline.py) | Analysis, planning, rendering and embedding reindex jobs |
| [`signals.py`](../vmerger/signals.py), [`montage.py`](../vmerger/montage.py) | Local picture and sound measurements, scene selection, style budgets, chapters and timing |
| [`soundtracks.py`](../vmerger/soundtracks.py), [`film.py`](../vmerger/film.py) | Local audio shelf, licensed playlists, audio mixing, master and phone exports |
| [`contracts.py`](../vmerger/contracts.py) | Structured outputs, source bounds, music authorization and embedding normalization |
| [`jobs.py`](../vmerger/jobs.py) | Job claims, leases, cancellation and publication checks |
| [`providers.py`](../vmerger/providers.py), [`ai_config.py`](../vmerger/ai_config.py) | Provider adapters, model routes and call audit |
| [`storage.py`](../vmerger/storage.py), [`media.py`](../vmerger/media.py) | S3 verification, media probing and FFmpeg rendering |
| [`migrations/`](../migrations) | Database schema and incremental migrations |
| [`web/src/`](../web/src) | Stories, chat, sources, versions and measurement views |

## From footage to a film

The Windows app starts in **Local edit**. An explicit request in **AI models** starts a background download of the files listed in the installer. Both the API and the worker read an activation flag in the private directory for that session. Switching modes waits for the user to finish active jobs. The next launch uses a new directory and starts with AI off.

The [automatic montage workflow (Russian)](montage.md) sends a style, target duration, playlist policy, export settings and optional brief to the existing messages endpoint. The server snapshots source IDs in import order and preserves the parent version. A local request queues a `build_project` job explicitly marked `local_montage` on the render queue. It estimates movement and sound levels on this machine and creates no provider. Other planning jobs stay disabled in Local edit.

With AI analysis enabled, the director and editor rank a compact catalog of observed scene IDs. The music role can choose from confirmed project audio when the playlist is automatic. A deterministic compiler checks source bounds, preserves complete transcript ranges, resolves timing in frames and assigns chapters. The reviewer receives the actual chosen cuts and their evidence. Automatic rebuilds start from the project sources. Manual timeline revisions retain the resolved playlist and export profile.

For montage exports the worker encodes each video segment and writes its location audio as exact-length stereo PCM. It mixes the score before the final AAC encode. A requested mobile copy uses the same verified master and a separate preview object. Both uploads must verify before one fenced transaction publishes the version. Automatic copies of public credits come from a locally configured playlist. Private rights notes and original camera tags stay out of the media.

Uploads pass through the API, which checks size and media metadata. Bytes are stored in S3, read back and hashed with SHA-256 before the object becomes available. Duplicate sources are reused within a project. Playback passes through an authenticated API route supporting byte ranges.

## Agent workflow

The following steps apply to [advanced analysis and chat](providers.md#advanced-routes). **Edit locally** uses measurements from the video and audio. **Cloud drafts** sends a separate, user-approved request from the API and shows the proposed shots before any edit is saved.

Analysis downloads each source into temporary storage and creates a reduced proxy or a set of frames. The analyst returns scene descriptions and time ranges. VMerger checks those ranges against the original duration and stores embeddings of the scene descriptions in PostgreSQL.

<details>
<summary>Follow a chat request through validation and export</summary>

```mermaid
flowchart TB
    V["Uploaded clips"] --> A["Analyst<br/>Scenes + source times"]
    A --> C[("Scene catalog + embeddings")]
    C --> D["Director<br/>Group events into stories"]
    U["Brief or chat revision"] --> D
    D --> M["Music<br/>Choose a track or no music"]
    L[("Imported music<br/>Confirmed usage rights")] --> M
    M --> E["Editor<br/>Cuts · pacing · allowed effects"]
    E --> B{"Plan validation"}
    B -->|valid| Q["Reviewer<br/>Source support + user constraints"]
    B -->|invalid| X["Stop by default"]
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

</details>

The planning pipeline uses these roles:

| Role | Input and output |
|---|---|
| Analyst | Video proxy or sampled frames → scenes and source time ranges |
| Director | Brief, chat request, scenes and optional previous plan → proposed stories |
| Music | Story and imported music library → one authorized asset ID or no music |
| Editor | Story plan and request → clip order, pacing and supported effects |
| Reviewer | Scenes, request and validated plan → approval or issues |

Chat planning accepts up to 300 scenes and returns up to six stories. Each story passes through music selection, editing, validation and review. By default, a rejection stops the attempt. With `AI_CORRECTION=true`, the editor gets one extra attempt per planning job. The corrected plan goes through validation and review again.

Plans contain source UUIDs, clip ranges, effect names and an optional music asset. Validation enforces project membership, up to 300 clips of at least 250 ms each, source bounds, output duration and confirmed music rights. The renderer maps the four allowed effect names to fixed FFmpeg filters. Models cannot supply shell commands or arbitrary filter expressions.

Approved plans are immutable `edit_versions`. A render job downloads the required media, assembles video and audio, fully decodes the result and verifies its S3 upload. Only then can the version become current. FFmpeg scratch files are removed after processing.

## Version lifecycle

The timeline submits a plan to `POST /api/projects/{project_id}/cuts` with a request ID, a parent version for revisions and an optional protected duration. The UI rounds the lock up to a clip boundary. [`edits.protect`](../vmerger/edits.py) compares the opening against the parent, including source ranges, effects, inserts and audio settings. [`commit_plan`](../vmerger/edits.py) saves the version and queues its render in one transaction.

A chat revision creates a planning job and then a separate render job. This sequence shows the successful path for one story; the same worker process can serve both queues.

```mermaid
sequenceDiagram
    autonumber
    actor UI as User / workspace
    participant API as FastAPI
    participant DB as PostgreSQL
    participant Plan as Planning job
    participant AI as AI router
    participant Render as Render job
    participant S3 as Private S3

    UI->>API: Message + request ID + current version
    API->>DB: Check ownership, deduplicate, enqueue
    API-->>UI: Accepted message

    Plan->>DB: Claim job with fresh lease
    Plan->>AI: Director → music → editor
    AI-->>Plan: Structured candidate plan
    Plan->>Plan: Validate sources, times, effects and music rights
    Plan->>AI: Review validated plan
    AI-->>Plan: Approved
    Plan->>DB: Check lease + expected version
    Note over DB,Plan: One transaction: immutable plan,<br/>render job, planning success

    Render->>DB: Claim render job with fresh lease
    Render->>S3: Download required sources
    Render->>Render: Validate, render, fully decode
    Render->>S3: Upload + read-back hash verification
    Render->>DB: Check lease + unchanged parent
    Note over DB,Render: One transaction: available media,<br/>ready render, current version, job success

    UI->>API: Poll project snapshot
    API->>DB: Read versions and job state
    API-->>UI: New version + render storage ID
    UI->>API: Play through authenticated media route
```

Heartbeats keep each lease alive during work. Validation or review failure stops planning. If a lease is lost or a newer version wins, publication is rejected; [failure recovery](operations.md#failure-recovery) covers retries and leftover objects.

## Jobs and concurrent edits

[`jobs.claim`](../vmerger/jobs.py) selects work with `FOR UPDATE SKIP LOCKED` in a short transaction. Each claim creates a fresh lease token. A heartbeat extends that lease while processing; expired work can be retried up to its attempt limit.

Before publishing, a worker locks the project and checks that its job still has a valid, uncancelled lease. Planning also checks the message's expected version. Rendering checks that the story's current version still matches the plan's parent. A late worker therefore cannot make an obsolete edit current.

Execution is at least once. Provider requests and temporary uploads may repeat after a failure; publication checks protect durable results. PostgreSQL and S3 do not share a transaction. Failed, unreferenced objects can be removed by [`cleanup.py`](../vmerger/cleanup.py); recovery of objects left in `writing` after a crash still needs operator attention.

API and workers share the same codebase. Worker pools can be split into `ai` and `render` queues. The browser polls project snapshots; there is no message broker or push event stream.

## Data and search

The initial schema is in [`migrations/sql/001_initial.sql`](../migrations/sql/001_initial.sql). Migration `001` loads it and adds evaluation observations; migration `002` allows reindex jobs.

- Projects own assets, scenes, messages, stories and jobs.
- Assets and renders reference verified storage-object metadata; media bytes remain in S3.
- Stories retain immutable plans and a pointer to the current rendered version.
- Scene embeddings use normalized 768-dimensional vectors and a profile key.
- `ai_calls` stores provider attempts; `eval_results` stores rule/provider observations.

<details>
<summary>Core data relationships</summary>

```mermaid
erDiagram
    PROJECT ||--o{ ASSET : owns
    ASSET ||--o{ SEGMENT : describes
    SEGMENT ||--o{ SEGMENT_EMBEDDING : embeds
    STORAGE_OBJECT ||--o| ASSET : stores
    PROJECT ||--o{ STORY : contains
    STORY ||--o{ EDIT_VERSION : retains
    EDIT_VERSION ||--o{ RENDER : renders
    STORAGE_OBJECT |o--o{ RENDER : stores
    PROJECT ||--o{ MESSAGE : records
    PROJECT ||--o{ JOB : queues
    JOB |o--o{ AI_CALL : audits
    JOB ||--o{ EVAL_RESULT : measures
```

This is a subset of the schema. `SEGMENT` is a scene; embeddings are keyed by scene and profile. `STORY.current_version_id` points to the published version, while `EDIT_VERSION.parent_version_id` preserves its predecessor. A render may lack a storage reference until ready. Project-scoped foreign keys prevent cross-project references.

</details>

Search is scoped to the authenticated project. Full-text search works without a model. Semantic search uses an exact query over the selected embedding profile; the schema's partial HNSW index is not a measured performance claim. A missing vector in the selected profile produces HTTP 409 until reindexing completes. Old profiles are retained.

The baseline also reserves tables for upload sessions, derivatives and provider files. Their complete lifecycles are not implemented. Use the API and migration code as the source of truth for supported operations.

## Boundaries and tradeoffs

Sessions use HttpOnly cookies. Mutating requests must include the expected origin and application header. The API checks project ownership and keeps S3 credentials on the server. For [cloud drafts](providers.md#cloud-drafts), the user can enter a provider key in the editor. Automated cloud analysis can send proxies with audio or sampled frames to the configured provider.

The alpha favors a small deployment: one database account, a single SeaweedFS node, API-mediated uploads and fixed rendering presets. It does not yet provide multi-user identity, resumable uploads, a complete deletion workflow, sandboxed media processing or high availability.

[Provider configuration](providers.md) covers model routing and failover. [Testing](testing.md) describes what is exercised; [operations](operations.md) defines the measurements.
