# VMerger

VMerger is a local video editor that turns a folder of clips into a first cut. Pick a style and length, lock the parts you like, then replace individual shots and compare the MP4 exports. You can edit without an AI account.

**[Download source ZIP · 5.5.1 RC2](https://github.com/Chaapa/VMerger/archive/refs/tags/v5.5.1-rc.2.zip)** · [SHA-256 and scan results](docs/verification/5.5.1-rc.2.md) · [Setup in English](docs/first-run.md) · [Инструкция на русском](docs/first-run-ru.md)

## Example edit · Seoul & Jeju

I asked VMerger to make a 24-second travel film from ten clips. The first cut missed the coast. At **0:36** I lock the first five seconds and replace two shots. The finished film starts at **1:00**.

[![Watch the example edit of a trip to Seoul and Jeju](docs/images/seoul-jeju.jpg)](docs/demo/seoul-jeju-en.mp4?raw=true)

**[Download the English demo](docs/demo/seoul-jeju-en.mp4?raw=true)** · 1:24 · MP4 · 19 MB · [Compare the two cuts frame by frame](docs/korea-demo.md)

## Try it from GitHub

The [source ZIP](https://github.com/Chaapa/VMerger/archive/refs/tags/v5.5.1-rc.2.zip) builds the editor on your computer. Extract it to a new folder. The demo shows Studio 5.3.

**Windows download notice.** Defender quarantined an earlier archive. The [5.5.1 RC2 scan](docs/verification/5.5.1-rc.2.md) found no threats. If you see a warning, stop and [check the download](docs/downloads.md).

To get the same revision with Git, use a fresh folder.

```sh
git clone --depth 1 --branch v5.5.1-rc.2 https://github.com/Chaapa/VMerger.git VMerger-test
cd VMerger-test
```

Choose one launch method. The first run downloads dependencies and builds the app. If you have an older installation, stop it first and follow the [isolated setup instructions](docs/first-run.md) to keep the projects separate.

| Platform | Install first | Launch from the project folder |
|---|---|---|
| [Windows 11 x64](docs/first-run.md#windows-11-x64-without-docker) | Python 3.12 x64 with Tk and `py`, Visual Studio Build Tools with **Desktop development with C++** | Double-click **Start VMerger.cmd** and accept setup. The editor opens automatically. |
| [Windows with Docker](docs/first-run.md#docker-on-windows-macos-or-linux) | Python 3.10+ and Docker Compose | `py -3 scripts/desktop.py --build` |
| [macOS or Linux](docs/first-run.md#docker-on-windows-macos-or-linux) | Python 3.10+ and Docker Compose | `python3 scripts/desktop.py --build` |

**Start without AI.** VMerger signs you in locally and opens the editor. On Windows, start the app as a regular user. You can [add Whisper and Qwen](docs/first-run.md#add-local-ai-on-windows) later from **AI models → On this PC**. The download is optional.

### Try a protected edit

1. Choose **Try sample → Create cut**. Play the eight-second film and click **Download V1**.
2. Select **Lock first 5 seconds**. In clip 3, replace the blue source with **D - yellow.mp4**. Click **Create cut** again.
3. Switch between **V1** and **V2**. Both start with red and green. Only the last shot changes, from blue to yellow.

<details>
<summary>See the sample timeline with two locked shots</summary>

![Studio 5.3 timeline with the first two shots locked and yellow selected for the third shot](docs/images/timeline-5.3.png)

[Watch the 19-second sample recording](docs/images/local-edit.mp4?raw=true) from an earlier build.

</details>

Use **Stop** in the Windows launcher when you finish. With Docker, replace `--build` with `--stop`. Closing the editor window leaves the services running. [Troubleshooting](docs/first-run.md#if-something-goes-wrong) · [Platform testing status](docs/desktop.md#what-has-been-tested)

## Edit your own footage

Choose **New project → Choose videos**, enter a title and select **Create project**. Open **Timeline → Auto montage**, choose a style and duration, then click **Make montage**. To revise one shot, use **Unused footage → Swap shot** and save with **Create cut**.

| Editing option | How it works |
|---|---|
| **Local edit** | Uses picture and audio measurements for automatic cuts. Editing and rendering work offline after setup. |
| **On-device AI** | Choose **AI models → On this PC → Download models** on Windows. Select **Use for auto montage** to let Whisper and Qwen consider dialogue and scene content. |
| **Cloud drafts** | Open **AI models** to connect [ChatGPT, OpenRouter or a provider API key](docs/providers.md#cloud-drafts). Review the inputs before sending a request. File names and sampled frames are optional. Requests may incur charges. |

Cloud drafts suggest shots for the timeline. [Automated cloud analysis](docs/providers.md#advanced-routes) is a separate mode that can send video proxies with audio when you import files.

A workspace has one owner. Default limits are 128 sources per project, 10 minutes and 1,024 MiB per file, and 15 minutes per finished film. Uploads restart after interruption. A plan can contain up to 300 clips. The classic editor exports 720p30 H.264/AAC MP4. Auto montage also supports 1080p50 and a 480p25 phone copy.

## What the camera tests showed

I compared Studio 5.2 and 5.3 on 96 recordings from three occasions. Each version made two ten-minute films and two one-minute films. All eight exports decoded successfully and met the timing checks.

| Before manual edits | Studio 5.2 | Studio 5.3 |
|---|---:|---:|
| Cuts flagged as possibly interrupting speech | 28 / 178 | 21 / 176 |
| Speech retained by transcript timing | 900.10 s | 927.02 s |
| Sustained near-black footage | 4.0 s | 0 s |
| Shots longer than 12 seconds | 22 | 23 |

Five of the seven fewer speech alerts came from the Japan footage. Neither Korean sample had fewer alerts. These are detector results. Blind viewer ratings and a repeat of this comparison on 5.5 are still pending.

[Measurements in JSON](experiments/results-5.3.json) · [Full report in Russian](experiments/results-5.3.md) · [Test suite](docs/testing.md)

## How it works

The React editor sends a proposed cut to FastAPI. The server checks source ranges, music rights and the protected opening before it queues a render. A worker runs FFmpeg, decodes the result and verifies the stored file. If rendering fails, you can still download the previous version.

```mermaid
flowchart LR
    UI["React editor"] --> API["FastAPI"]
    API <--> DB[("PostgreSQL + pgvector<br/>Plans, versions and jobs")]
    API <--> S3[("SeaweedFS / S3<br/>Footage and exports")]
    W["Worker"] <--> DB
    W <--> S3
    W --> F["FFmpeg<br/>Render and check"]
    classDef app fill:#e8f3ec,stroke:#4c7a60,color:#183d2b
    classDef data fill:#f7f1df,stroke:#9a824d,color:#4a3d20
    class UI,API,W,F app
    class DB,S3 data
```

- [Architecture and code map](docs/architecture.md) · [AI planning workflow](docs/architecture.md#agent-workflow) · [Provider configuration](docs/providers.md)
- [Development and testing](docs/testing.md) · [CI results](https://github.com/Chaapa/VMerger/actions/workflows/ci.yml) · [Windows setup](docs/local-setup.md) · [Server deployment](docs/deployment.md) · [Operations](docs/operations.md)
- [Editing guide in Russian](docs/montage.md) · [Music search and credits](docs/providers.md#music-search) · [Evaluation protocol](experiments/README.md)

## License

[MIT](LICENSE). Dependencies, model weights and imported media retain their own licenses.
