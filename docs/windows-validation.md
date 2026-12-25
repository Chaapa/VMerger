# Windows validation

The following measurements and launcher screenshots describe earlier portable test archives. For the current source checkout use the [first-run guide](first-run.md). The editor now starts in **Local edit** with optional model setup inside **AI models**.

## Studio 5.3 · 21 December 2026

The private Windows x64 archive contains 8,607 files. It takes 215,381,372 bytes compressed and 568,197,179 bytes extracted. SHA-256 is `ba1fade00b417b5a3567d39a158ab39d44605c8962526a2f71e44d6cf5590c5b`. The build reused a verified runtime and external tools after matching dependency pins. The application, experiment tools and compiled frontend were checked against the current working tree. Personal recordings and model weights are excluded.

The [archive checks](../scripts/test_windows.py) ran on Windows 11 x64 build 26200 with a disposable data folder, separate launcher paths containing Cyrillic and spaces, external HTTP proxies pointing at an unused local port and only System32 on PATH. The test covered duplicate launch, two exports, original file persistence, cancellation, recovery, worker failure, port conflict and cleanup. It also checked the experiment commands, made a synthetic offline montage and resumed it. The environment had no OS-level network isolation. Testing on a second PC is still pending.

| One measured run while processing a separate film | Observed |
|---|---:|
| First start | 44.80 s |
| Restart | 26.38 s |
| Restart after cancellation | 26.38 s |
| Two sample exports | 7.52 s and 8.00 s |
| Summed idle working sets | 462.5 MiB |

The Windows Python run passed 299 tests including service integration and a camera MTS file. Statement coverage reached 92.91%, branch coverage 83.33% and combined coverage 90.14%. The [final editing pass](../vmerger/final_cut.py) reached 90.09% combined coverage. Starlette issued one deprecation warning about httpx in TestClient.

TypeScript, the frontend build, ten frontend tests and five Chrome editing scenarios passed. The browser run covered music discovery, automatic montage with a phone copy, a protected opening with a swap and undo, file selection and reselection in the new-project dialog at 390 px, and three real uploads of generated clips with trim, reorder and revision.

The [Korea demo](korea-demo.md) uses selected silent excerpts and two manual changes. The [automatic comparison](../experiments/results-5.3.md) uses separate unedited exports with camera sound. No viewer preference has been recorded.

Chrome played all eight local comparison videos and all four films with editorial notes. The checks covered time-synced switching, jumping to notes, ratings before and after the reveal, downloading a temporary ballot, resetting the session and a 390 px viewport. The browser test used an isolated profile. Its test responses were excluded from the results.

## Studio 5.2 · 21 December 2026

The [picture comparison](../experiments/results-5.2.md) uses three frozen edits and three candidate exports. The [quality protocol](../experiments/quality-ru.md) describes the checks. The ZIP runtime decoded all six files, reproduced the same metrics and HTML and verified the saved checkpoint without replacing it. The two versions of the control film have identical file hashes. The viewer export was exercised with temporary test responses. No human preference scores have been collected.

The Windows x64 archive contains 8,600 entries and takes 215,346,099 bytes compressed, 568,105,299 bytes extracted. SHA-256 is `12b6f0bb5ed47355cc4429ded5c1b645dcd9b3042acc6cffb89de5f92156e319`. The pinned runtime and external tools were reused after verifying the previous archive. The frontend and application files came from the working tree. Personal recordings and model weights are excluded.

The [archive checks](../scripts/test_windows.py) ran with a fresh data directory on the development PC, using paths with Cyrillic and spaces. They covered duplicate launch, two exports, restart, original media persistence, cancellation, worker failure, port conflict, cleanup and standalone experiment tools. No independent clean-machine test was performed.

| Measured on Windows 11 build 26200 | Observed |
|---|---:|
| First start | 43.91 s |
| Restart | 25.59 s |
| Restart after cancellation | 25.36 s |
| Two sample exports | 7.14 s and 7.03 s |
| Summed idle working sets | 471.4 MiB |

The integration run passed 263 Python tests with 92.85% statement coverage, 83.31% branch coverage and 90.11% combined coverage. The new picture selection module reached 92.78% combined coverage. Starlette emitted a deprecation warning about httpx in TestClient. Two checkpoint tests were added afterward. The final focused run passed 30 tests including both additions.

TypeScript, the frontend build, six frontend tests and three Chrome editing scenarios passed. A separate component check exercised both saved versions and Restore REC with two overlays. The local comparison page played all six videos in Chrome. The browser check covered time sync, pre-reveal ratings, blank and zero responses, export, a new session and a 390 px viewport. No viewer data was uploaded.

## Studio 5.1 · 21 December 2026

The [results from camera footage](../experiments/results-5.1.md) compare local selection with Whisper and Qwen. These tests run separately from the launcher and synthetic editor checks below.

The private ZIP contains 8,597 entries, 215,329,094 bytes compressed and 568,058,332 bytes extracted. SHA-256 is `231635c995362d5ca6c897b00c609a0350ddec3cfda5e4bb418e5f2b6ade1f46`. The build reused the verified Studio 5 runtime and tools after checking the pinned dependencies. It includes a fresh frontend bundle, application code and the paired experiment tools. Models and user media are excluded.

[Archive verification](../scripts/test_windows.py) checked an extraction with Cyrillic paths, isolated data, duplicate startup, two distinct saved exports, persistence across restart, cancellation during a render, worker failure, port conflict and cleanup. It then exercised the four experiment entry points, rendered three synthetic input videos without workspace services, and resumed the trial without replacing the MP4.

One isolated launch run from the private Studio 5.1 ZIP on Windows 11 x64 build 26200, 21 December 2026. A separate data directory and the application path both used Cyrillic and spaces. The headless launcher ran with System32 on PATH while another montage was running. These are elapsed times on the development PC. A clean machine and Windows 10 remain untested.

| Measurement | Observed |
|---|---:|
| ZIP size | 215,329,094 bytes |
| First launch to API and worker readiness | 43.67 s |
| Restart to readiness | 26.86 s |
| Summed idle process working sets, including shared pages | 469.2 MiB |
| V1 / V2 submission to observed publication | 7.08 / 7.92 s |
| Startup after cancellation | 25.34 s |

The final backend run with PostgreSQL, S3, FFmpeg and a camera input passed 243 tests. Coverage was 92.82% for statements, 83.21% for branches and 90.08% combined. The Starlette client emitted one httpx deprecation warning. An earlier run had one Tk initialization error reading scale.tcl. The file was present both locally and in the ZIP. A targeted rerun passed, followed by a full run using pytest's Python stream capture.

Six frontend tests and three Chrome editing scenarios passed. The separate A/B player was checked with local files in Chrome, including seeking between versions, pre-reveal vote preservation, JSON export and a 390 px viewport. No human votes were collected. A separate on-device smoke test on a short camera clip verified both the Whisper and Qwen 4B cache hits and cache clearing. We did not measure an end-to-end speedup from reuse.

## Earlier build · 15 December 2026

The starting point was main at c98cd30aecf44a514777aa66c2c821859d26af2c. A separate local checkout kept the older workspace and its private settings intact. No release or recording was published.

## Results

- The baseline passed 74 Python tests including PostgreSQL, pgvector, SeaweedFS and FFmpeg integration, three frontend tests and one Chrome smoke test. The original FFmpeg URL returned HTTP 404. The replacement mirror matched the exact pinned SHA-256.
- The final integration run passed 87 Python tests. Backend statement coverage was 92.30%, branch coverage was 81.63% and combined coverage was 89.82%. The project coverage checks passed. The TestClient emitted one Starlette warning about its httpx integration.
- Three Vitest tests, the TypeScript/Vite production build, Ruff checks and three Playwright cases in Chrome passed. The browser cases covered the sample, three generated uploads in landscape, portrait and square shapes, playback and MP4 downloads. One source was silent. Cases used test credentials and generated material only.
- Both scripted outputs decoded fully at 1280 × 720, 30 fps, H.264 and AAC, with a measured duration of 8.021333 seconds each. Red and silent green were preserved through five seconds. Blue at 880 Hz became yellow at 440 Hz. The API rejected a change to the protected second clip and a stale V1 revision. Request replay produced the same identifiers.
- The headless ZIP test ran from a new Cyrillic path with spaces. It verified startup, duplicate launch, export, restart, original file availability, matching export hashes, cancellation during a render, worker loss, port conflicts and process cleanup. No test listeners remained at shutdown. The Windows shell launched Start VMerger.cmd. The interactive Start button opened the local sign-in page in Chrome and Stop returned all components to Stopped. Source-mode startup and shutdown also passed after correcting virtual environment child identification.
- The original tested archive had 8,551 entries, 205,689,876 compressed bytes and 567,182,872 extracted bytes. The local SHA-256 is `8aec1b56ba2a591269d4c124c541821672c609dcb27bed7fcb69920def77f2c8`. Archive checks verified ZIP member integrity, rejected private paths and media and scanned for the generated installation and test secrets. The packaged runtime never enters the virtual environment branch. A subsequent source-only adjustment selects the actual interpreter child of the Windows venv launcher.

## Desktop launcher update

The [startup window](images/launcher-start.png) and [ready window](images/launcher.png) were rendered using test states with the packaged Tk runtime. **Start editing** opens the default browser. **Service details** lists six component states and links to the data folder and log. It opens automatically for errors. The key stays out of URLs and is copied only on request.

The updated ZIP has 8,556 entries, 205,948,498 compressed bytes and 567,491,099 extracted bytes. SHA-256 is `db0c8da44276ee5565320ba5ac2713e4dd0738b3955a355ad4475959b8bdc9d9`. The updated files are the launcher, its view, four local UI assets and the Windows guide. Every extracted entry was checked against its input. The supervisor, browser build, runtime, application services and media tools are unchanged.

The 72 non-integration tests passed, including six launcher cases covering 100%, 125%, 150% and 200% layout scales, a small display, mode selection, declined cloud confirmation, browser opening, copy feedback and busy-job shutdown with a test supervisor. The extracted pythonw.exe and real supervisor also handled a deliberately occupied local port in a separate data directory. The current workspace stayed online. Full startup, render and restart numbers above refer to the earlier archive.

## Implementation map

- The Windows entry point and the scripts launcher, launcher_ui, native, serve, configure, bootstrap_windows, build_windows and test_windows manage setup, service readiness, ownership, shutdown, packaging and verification.
- The API, edits, pipeline, media, jobs and worker modules implement manual requests, sample generation, plan validation, versioning, progress, cancellation and exports. The config, ai_config and providers modules implement mode selection, routing and transport restrictions.
- The React main and Timeline components, types and timeline styles add the source bin, preview, timeline, licensed music, history and download controls to the existing workspace.
- Tests, workflows, the two guides, provider and architecture notes, the local recording and the experiments directory document and exercise the changes.

## Limits of this evidence

The host was Windows 11 x64 build 26200 with developer tools installed. The ZIP test removed developer tools from the child PATH and set unreachable external proxies. The network guard in the integration test allowed only local service addresses. The machine was not physically disconnected. No clean VM, separate non-administrator account, Windows 10, literal Explorer double-click or physical clipboard paste was tested. The browser suite supplied a test key programmatically. Stop with an active job was tested through the same headless supervisor.

The AI tests used scripted responses and annotations. The scoped rooftop check depends on scene descriptions and recognizes a limited set of phrases. No live model, paid API, personal footage or human preference panel was used. The evaluation directory contains a protocol, 26 tasks and a scorer. Real comparative results remain open. The ZIP is for private testing. Public distribution requires a separate license and source review.
