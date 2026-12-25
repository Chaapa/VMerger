# VMerger for Windows 11 x64

## Studio 5.5.1 RC1

**Portable Windows ZIP** · Extract the whole folder, then double-click **Start VMerger.cmd**. You can try the sample without installing Python, Visual Studio, Docker or AI models. Close any running copy before starting this one. If your antivirus flags the file, stop and leave it in quarantine.

**Starting from GitHub?** [Setup instructions in English](docs/first-run.md) · [Инструкция на русском](docs/first-run-ru.md). The source ZIP builds the editor locally. The portable ZIP instructions below apply to separately built archives.

Double-click **Start VMerger.cmd**. The launcher starts in **Local edit**, opens your workspace, signs you in and minimizes. You can edit immediately without downloading AI models. For optional [on-device editing](#optional-on-device-montage), open **AI models → On this PC** in the editor.

Open **AI models** in the launcher or editor to use a hosted model alongside local editing. Choose **GPT → Continue with ChatGPT** for eligible ChatGPT plans. For Claude, Gemini, Grok, DeepSeek, Perplexity or Mistral, use OpenRouter sign-in or a direct API key. Keys stay in the local API’s memory for up to an hour. **Use local only** clears all cloud draft connections in this browser.

Choose **Use for cloud drafts** and open a project. In **Timeline → Cloud drafts**, review which clips, names and frames to send, confirm the request and select **Suggest a cut**. A request can incur charges. **Use on timeline** loads the suggested shots for editing. **Create cut** saves a version. **Auto montage** uses the local settings you selected.

When a local montage fails, open the project and choose **Retry montage** to use the previous settings with the current sources. The total duration of your footage can exceed the export limit.

## Studio 5.3

Select **New project → Choose videos** to import straight into a new workspace. The progress bar shows the current job. Time remaining is a rough estimate based on observed progress, and resets on retries or stalls. Analysis and rendering are separate jobs.

On a new directed film with full review, the last pass looks for clipped phrases, a reaction that continues beyond a cut and small gaps between consecutive takes from the same recording. It can shorten unprotected scenery or remove a completely dark silent view. It keeps the total length and avoids reusing footage. Check warnings for possible personal details and requests to stop filming. Speech recognition can miss both.

Choose **Shot → Unused footage → Swap shot** below the timeline to replace one scene at the same duration. For dialogue, **Add cutaway** offers a silent insert while preserving camera audio. It needs room in the source, a compatible dialogue clip and no existing inserts. **Undo swap** reverts the latest change. Click **Create cut** to save a new export. Always review the replacement before sharing.

See the [comparison instructions](experiments/release-ru.md) for controlled 5.2 and 5.3 runs.

## Picture review

For a directed montage select **Whisper + Qwen**, **Story** or **Travel diary**, a current editing rhythm and **Check every dialogue**. A final picture pass looks for unused footage from the same recording when the lens is blocked. During longer conversations it can ask the local model to select a related detail or reaction from a small set of alternatives. The pass keeps the original camera audio and existing edits.

Open **Editing choices** on a saved film to review the inserts. Use **Remove insert** on the timeline to revert an individual cutaway. **Restore REC** restores the whole recorded scene with its waveform. Export a new version to save the change.

The [version comparison guide](experiments/quality-ru.md) shows how to lock the input sample, compare both versions and export viewer ratings. There are no personal video files in the ZIP.

## Timeline and analysis

Click a numbered segment on a draft to check a join with camera audio before exporting. You get up to three seconds on each side. The preview omits the final score, inserts and titles. Click a segment on a saved version to seek to it. **Opening (s)** controls how much of the start to protect, rounded up to a clip boundary. Manual versions retain the original director’s outline for reference.

**Reuse analysis in memory** is optional in Whisper + Qwen. The worker keeps up to 128 transcripts and 1,024 scene choices in memory. It still decodes media, verifies the inputs and repeats finishing checks. Stop the application or make a new on-device montage with reuse disabled to clear that worker’s cache.

The [paired test](experiments/paired-ru.md) compares a local edit and a model-assisted edit on the same files without starting the workspace services. All exports and evaluation data stay on this computer.

This private test build includes the browser interface, CPython, PostgreSQL 18 with pgvector, SeaweedFS and FFmpeg. Use an up-to-date Chrome or Edge browser. The portable ZIP needs no model, Docker, Node, package manager or compiler.

## First cut

1. Extract the entire ZIP into a new local folder. Double-click **Start VMerger.cmd**. The editor opens automatically. Initial setup creates private data in `%LOCALAPPDATA%\VMerger`. Allow at least 1 GB of free space plus space for your footage, exports and temporary files.
2. At **Ready**, the launcher opens the editor in an Edge or Chrome app window when available. Choose **Open in browser** for a regular tab. Either button starts a session automatically with a single-use link that expires after 90 seconds. If you need a manual sign-in, use **Service details → Copy workspace key** and **Sign in manually**. Keep the key private.
3. Choose **Try sample** and **Create cut**. In the eight-second sample, red has a low tone, green is silent and blue has a high tone. For your own files use **New project**, then **Add videos**. Check In and Out in seconds, select effects and use the arrows to reorder. The plus button appends a source. The preview shows the selected original or a completed export. Press **Create cut** to see edits.
4. Select **Lock first 5 seconds**. The displayed protected duration includes the whole clip containing the five-second mark. In clip 3 choose **D - yellow.mp4**. Click **Create cut** again. Select **V1** or **V2** above the preview and click the corresponding **Download** link. Versions are saved after export. Unsaved timeline changes stay in this tab.
5. Press **Stop** in the launcher before moving or backing up data. During a render choose to wait or cancel. Closing the browser alone leaves the services running. Use **Start editing** to restart.

## Optional on-device montage

In the editor, choose **AI models → On this PC → Download models**. You can close the panel and keep editing. Reopen it to see progress, cancel the download or retry after a network interruption. The installer downloads approximately 3.27 GB and verifies SHA-256 checksums for [Whisper](https://huggingface.co/ggerganov/whisper.cpp), [Qwen3-VL 2B](https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct-GGUF), [whisper.cpp](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907) and [llama.cpp](https://github.com/ggml-org/llama.cpp/releases/tag/b13548). Allow about 6 GB of free space for installation. The tested configuration uses an NVIDIA RTX 3050 8 GB. The model folder defaults to `.local/offline-ai` inside the application. An absolute `LOCAL_MODELS_DIR` in your private environment can point to an existing installation.

When installation finishes, select **Use for auto montage**. Choose **Turn off on-device AI** between jobs to switch back. The next launch starts in **Local edit** and reuses the installed files when you opt in again. For a manual installation in the default folder you can also run **Install local AI.cmd** while VMerger is stopped.

To add [Qwen3-VL 4B](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF), run **Install local AI 4B.cmd**. This checks for the base installation, verifies another 2.95 GB of weights and keeps Qwen 2B installed. In **Timeline → Auto montage → Local model**, choose 4B to use it for all video and dialogue decisions. A new project uses 4B when installed, otherwise 2B. If memory is tight, select 2B again before starting a new job.

**Install local AI 8B.cmd** adds [Qwen3-VL 8B](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-GGUF) and its projector, about 5.78 GB. Select 8B manually. On a PC with 8 GB of VRAM it may take several minutes to load. **Install audio AI.cmd** adds [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6), [YAMNet](https://huggingface.co/mydubber-org/yamnet-onnx), [CAM++](https://huggingface.co/Aivo/speaker-diarization-models) and their CPU runtime. Stop VMerger before installing. The ZIP does not include model weights.

Add videos, open **Timeline → Auto montage**, choose your soundtrack and enter optional direction. **Make montage** runs Russian transcription first, then scores sampled frames and dialogue on this PC. The two models run sequentially. The Qwen server uses a temporary token and loopback port for the job. Raw transcripts and sample frames are temporary. This mode has no paid fallback, chat or embedding service. **Local AI** remains available for separately configured local providers.

## Studio 5 editing rhythm and local music

In **Whisper + Qwen → Timeline → Auto montage**, enable **Director and critic** and choose **Story** or **Travel diary**. **Editing rhythm** offers **Director’s choice**, **Pulse**, **Observe**, **Playful** and the earlier Studio 4 rhythm. One local model takes separate directing, picture editing and sound editing passes. Only Story can propose a new order inside a run of views. Both modes can use beat-length timing changes, J and L cuts, natural sound breaks and per-cue loudness matching. Review the timeline and privacy flags before sharing. Frame sampling can miss personal information.

After **Install audio AI.cmd**, run **Install visual AI.cmd** for the optional 24 MB [DINOv2 Small](https://huggingface.co/Xenova/dinov2-small) image matcher. Without it, the editor still considers motion and light.

**Install music.cmd** installs up to 130 recordings directly from their publishers into `.local/soundtracks` in the application folder. Allow about 662 MB. To check hashes without downloading, run `runtime\python.exe -m scripts.install_music --verify`. For a custom `SOUNDTRACK_DIR`, use the same path with `--folder`. If this library is available, new on-device projects enable **Soundtrack → Auto · match chapters → Local collection**. The editor auditions up to 18 candidates locally and adds only the selected recordings to the project. It prefers fresh audio based on the owner's recent completed exports, across projects. Small pools and long chapters can still result in repeats. A requested genre is a preference. Pick a fixed playlist to insist on a particular song.

Include the generated public music credits in your description or end credits. See [NiftyShelf](https://niftyshelf.com/license/), [AudionautiX](https://audionautix.com/creative-commons-music) and [Incompetech](https://incompetech.com/music/royalty-free/licenses/). The ZIP contains the installer and catalog only.

## Travel films

In **Whisper + Qwen**, select **Friends on tour → Director and critic → Story structure**. Choose **Story** for a possible flash-forward and visual callbacks or **Travel diary** for a chronological edit. **On-screen titles** offers Atlas, Minimal and Off. **Check every dialogue** and **Make a separate outtakes reel** enable the extended checks and a second film from unused material. Choose **Auto · match chapters** with cleared music in the project. Click **Make montage** to plan from the original recordings.

Inspect **Director’s outline** for the planned story. In **Final review**, click warnings to inspect the film before sharing. Place names and recurring character mentions are estimates from speech. The local visual check samples one frame per second. It may miss private information and does not redact it. Check the outtakes separately. See the [Russian editing guide](docs/montage.md).

## Data, privacy and updates

Choose **Service details** and **Open data folder** to find the private workspace. It includes the environment file, provider configuration, database and media store. The desktop launcher binds to 127.0.0.1. The default API port is 8000, PostgreSQL uses 55432 and S3 uses 8333. A port conflict stops startup. Close the other service or change the corresponding local URL in the private .env. Keep the APP_ORIGIN identical to the API address. Do not expose the machine's private service ports.

Local edit keeps background model jobs and semantic search off. You can enable individual cloud drafts under **AI models** without restarting. For a custom server or automated cloud analysis, press **Stop** and choose **Advanced** in the launcher. Local AI requires compatible endpoints with literal loopback IPs for every route, including backups. Cloud AI can send proxies with audio or sampled frames, prompts, scene descriptions, plan data and music metadata to the displayed providers and may cost money. A configured role does not confirm a working model. Do not use personal footage for provider tests without permission.

Before updating, stop the app and copy the **entire data folder** as one backup. Preserve .env, config, pgdata, seaweed and s3.json together. Extract a new version alongside the old one. Never overwrite a running installation. Keep the old application until opening a project and playing both exports works. If migration fails, stop and restore the whole matching backup and previous application. A PostgreSQL major version change needs an explicit database migration. Source checkouts keep .local and their root .env separately. No projects are moved automatically.

Choose **Timeline → Auto montage** to create a film from the imported videos. **Friends on tour** targets 15 minutes with room for conversation. **Highlights** targets three minutes, **Cinematic** eight. **Vlog** keeps more narration, **Party** favours motion, **Memories** leaves room for quiet moments and **Director’s cut** prioritises longer exchanges. You can change the target, choose up to six licensed tracks and include a 480p phone copy. Select **Make montage** for a fresh version from the sources. Use **Create cut** for manual revisions. In **Whisper + Qwen**, describe specific moments in **Director’s notes**. Keep **Soundtrack → Auto · match chapters** to score the trip from licensed project audio, set **Music style** and review the result under **Chapters and music**. **Saved mix** can import a previously configured local collection after rights confirmation. **Choose playlist** plays songs in your order. **Original sound only** keeps the camera audio. Music discovery starts locally. Online search sends the selected genre to catalogs when requested or explicitly enabled for future searches. The browser remembers the last chosen genre. **Local edit** uses sound levels and picture changes. Configured AI providers can interpret scenes and transcripts. The [editing recipe](docs/montage.md) explains the workflow.

Leave **Director and critic** checked for the local finishing pass. Put a phrase in quotes in **Director’s notes** to prioritise it when Whisper recognises the words. The storyboard review runs with at least three candidates. In **Friends on tour** Qwen can follow a request across the cut to recover the reply. VMerger borrows time from repeated views and rechecks uncertain speech timings with Whisper.

During a dark or rotated shot, the editor can show up to two unused portions of the same recording while keeping the original dialogue. Use **Remove insert** in **Timeline** to restore the original picture at the indicated time. Trimming a clip or changing its source clears both inserts.

Auto scoring tries to place recurring musical passages between conversations. **Chapters and music** shows track offsets. With **Check every dialogue**, Whisper compares all designated speech clips before and after the mix. A single quieter audio pass can lower the music under individual scenes. The audio pack adds hints for speaker changes, laughter and singing. With **Reduce dialogue noise**, the editor also auditions DeepFilterNet and keeps the previous sound if speech recognition suffers. These are estimates. Check wind noise, overlapping voices and any timecodes in the completion message. With the full check off, Whisper samples up to six excerpts. **Stabilise video** increases export time and can create edge artefacts during fast pans.

Enable **Make a separate outtakes reel** for a second story of up to three minutes with location audio. The editor excludes footage already used by the main edit and its inserts. A bonus is created only when suitable footage remains. Check it for private details before sharing.

If startup fails, the launcher opens **Service details**. Check the highlighted message and choose **View log** for launcher.log. Fix the issue, then use **Try again**. If services are still running, use **Stop** before restarting. Keep .env, s3.json and metrics-token private. For manual edits, clips must be at least 0.25 seconds long. New installations allow 128 sources per project, 1,024 MiB and 600 seconds per source, 300 clips and 900 seconds per export. Existing private .env limits take precedence. Supply a rights note before adding music in **Sources**.

## Build notes

For private local evaluation. No public release or redistribution approval is implied. See dependencies.json, runtime.lock, web/pnpm-lock.yaml and the bundled license files. The [Gyan FFmpeg essentials build](https://www.gyan.dev/ffmpeg/builds/) identifies GPL v3 and its source commit in tools/ffmpeg. Review [FFmpeg licensing](https://ffmpeg.org/legal.html) and arrange corresponding sources for the exact build and linked libraries before any distribution. The [PostgreSQL license](https://www.postgresql.org/about/licence/), [pgvector license](https://github.com/pgvector/pgvector/blob/master/LICENSE) and [SeaweedFS license](https://github.com/seaweedfs/seaweedfs/blob/4.49/LICENSE) accompany their binaries. Third-party notices and redistribution terms must be reviewed again before release.
