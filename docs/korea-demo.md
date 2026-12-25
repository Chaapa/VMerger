# Example edit · Seoul & Jeju in 24 seconds

**[Watch the English walkthrough](demo/seoul-jeju-en.mp4?raw=true)** · 1:24 · MP4 · 1080p60

I gave VMerger ten clips from a trip to Korea and asked for a 24-second film with the sea, the palace and a sunset over Seoul. The first cut missed the coast. In the demo I lock the first five seconds, replace two shots and compare the two exports.

## The recording

| Time in the demo | What happens in Studio 5.3 |
|---|---|
| 00:05 | Ten preselected excerpts from a personal trip go into a new project. They total 81 seconds. Camera audio was removed before import. |
| 00:12 | I choose **Cinematic**, set the target to 24 seconds and keep the original sound setting. |
| 00:19 | I enter “Keep the sea, the palace and a sunset over Seoul.” |
| 00:26 | VMerger uses Qwen3-VL 2B on this PC to plan the edit. The walkthrough skips most of the processing time. |
| 00:31 | The first cut has four shots. The coast is missing. |
| 00:36 | I lock the first five seconds, replace shot 3 with the Jeju coast and swap shot 4 for the Seoul sunset. |
| 00:55 | I switch between V1 and V2 and download the revision. |
| 01:00 | The revised film plays in full at normal speed. The walkthrough adds its own music and closing titles. |

There is no speech to transcribe in this example. The [separate automatic comparison](../experiments/results-5.3.md) uses full recordings with sound and a larger model. It measures the first export before any manual changes.

## Did the protected opening survive?

Both downloads contain 720 frames at 1280 × 720, 30 fps. The first 150 decoded frames, exactly five seconds, match. The first different frame is number 376 counting from zero, at 12.53 seconds. A total of 344 frames changed. These checks cover one pair of exports on one machine.

| Frames, zero-based | Automatic cut | Revised cut |
|---|---|---|
| 0–149 | Cable car | Locked opening |
| 150–375 | Palace walk | Kept |
| 376–521 | Garden pavilion | Jeju coast |
| 522–719 | Stone figures | Seoul sunset |

To repeat the opening check with your own two 30 fps downloads, run these commands in the directory containing the videos. The two SHA-256 values should agree for an unchanged five-second opening.

```sh
ffmpeg -v error -i V1.mp4 -map 0:v:0 -frames:v 150 -pix_fmt yuv420p -f hash -hash sha256 -
ffmpeg -v error -i V2.mp4 -map 0:v:0 -frames:v 150 -pix_fmt yuv420p -f hash -hash sha256 -
```

[Try the same workflow with synthetic footage](../README.md#try-a-protected-edit). The source package excludes the camera originals, project database, model files and access tokens.
