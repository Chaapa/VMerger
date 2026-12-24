# Local evaluation protocol

The [Studio 5.3 results](results-5.3.md) compare complete edits on matched recordings. The [release protocol](release-ru.md) includes a local blind player, separate measurements of confirmed mistakes and a predeclared acceptance checklist. Automatic warnings are prompts to review footage.

The [full-length results](results-long-5.2.md) cover two ten-minute films. The [protocol](long-ru.md) measures one fresh on-device edit per complete collection. It includes local playback, timecoded observations and a separate technical checkpoint.

The [Studio 5.2 results](results-5.2.md) measure changes to the picture on an existing edit. [Version checks](quality-ru.md) document the frozen inputs, paired renders, automated thresholds and viewer measurements.

See the [real-footage pilot results](results-5.1.md) and [paired local montage protocol](paired-ru.md). They cover the on-device editor and the local picture and sound baseline. The synthetic chat tasks below measure a different workflow.

Use the four four-second generated sources from **Try sample**. The project is created locally. No footage or credentials are part of this directory. The initial edit for revisions and conflicts is A2 B3 C3. A is red with 220 Hz, B is green with no audio stream, C is blue with 880 Hz and D is yellow with 440 Hz. The test corpus is synthetic. It can test time, order, effects, sound and refusal. It cannot measure recognition of complex real events.

The first four entries in [briefs.json](briefs.json) are for development. Freeze prompts, budgets and route versions before the 22 held-out cases. Only the prompt, source catalog and initial edit are model inputs. The expected field is a scoring key. A number after a letter means duration in seconds. An optional @ specifies the source offset. A suffix names the effect. All other effects are none. No music is licensed for these projects.

## Comparison

1. Use a single permitted local model profile and a fixed scene catalog for all arms. Check sampled frame descriptions, structured JSON and 768-dimensional embeddings independently. Record actual inference times and the model version. An image-only adapter cannot identify a tone. Give each arm the same audio metadata for these tasks.
2. Run direct planning, the role pipeline with AI_CORRECTION=false and the role pipeline with AI_CORRECTION=true. Use the same total token and monetary ceiling across arms, including review, retries and correction. A direct plan also passes the shared source, music, time and protected-prefix checks. Never use fixtures to judge understanding. Record a failure if the budget runs out.
3. Grade each required cut against its key and the decoded result. Refusal succeeds only for the stated impossibility. For revisions, check both the intended change and the protected opening. Keep costs for failed attempts. Leave unknown amounts null.
4. Save observations as local JSON lines, one per task per arm, with keys task, arm, prompt, model, attempts, success, reason, preserved, cost_usd, analysis_s, planning_s and render_s. Use arm values direct, roles and correction. Only include real model observations. Use null for stages that did not run. Run `python experiments/score.py observations.jsonl`. Keep reports outside Git.
5. For subjective scoring, remove identifying metadata from anonymous A/B exports. Randomize their left/right position independently per rater. Keep the key separately. Record a preference or tie in each trial and report the rater count alongside wins and ties. No ratings have been collected.
