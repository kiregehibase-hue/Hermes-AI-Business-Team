# YouTube production operations

## Scope

The local production path supports English, nine-minute science-fiction stories. The
`scifi_brief_v1` profile generates fiction from a bounded brief containing
`title`, `protagonist`, `setting`, `signal`, `keepsake` and `resource`.
The earlier `last_signal_v1` profile remains supported for checkpoint compatibility.
Both profiles require a completed, matching research handoff. The existing general
production integration remains available separately.

The scheduled worker processes registered workflows matching the local profiles.
It does not choose new topics, create research workflows or publish videos. To add
a brief, create a production specification using the structure of
`youtube-local-production-v5.json`, a unique workflow ID and a matching completed
research handoff. Validate the brief and research before registering the workflow
with the existing CLI. The worker never invokes a publishing action.

## Research

The open research integration uses the English Wikipedia API and records the page
revision, attribution URL and extracted text. Source discovery and usable extraction
are separate checks. Content is attributed to Wikipedia contributors under CC BY-SA
4.0. The research result explicitly records that independent verification has not
been performed. Review source rights and factual claims before publication.

## Operations

Run commands from the workspace using the project virtual environment. Set
`$env:PYTHONPATH = 'src'` in PowerShell before invoking the CLI.

```powershell
.\.venv\Scripts\python.exe -B youtube_awake_worker.py --check
.\.venv\Scripts\python.exe -B verify_registered_youtube_task.py
.\.venv\Scripts\python.exe -B -m master workflow status last-signal-earth-local-production-v5-20261227
```

The Windows task named `Hermes YouTube Local Production` runs every 30 minutes
while the user is logged in. It uses a limited interactive token, does not wake the
PC, starts when available and ignores overlapping task instances. Worker output
is appended to `logs/youtube-awake-worker.jsonl`. The coordinator owns task leases
and retries. Failed or exhausted tasks are marked for recovery attention and are
never reset automatically. Completed artifacts are checked against their hashes.

The native task installer refuses to replace an existing task. The scheduled task
can be inspected or disabled in Windows Task Scheduler. Use the existing
coordinator and lease recovery tools to investigate a blocked workflow. Preserve
its checkpoints and artifacts when preparing a replacement workflow.

## Verification

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_youtube*.py'
.\.venv\Scripts\python.exe -B run_youtube_safety_regressions.py
.\.venv\Scripts\python.exe -B verify_finished_youtube_story_video.py
```

The video verifier reads the v4 checkpoint, verifies artifact hashes and streams,
fully decodes video and audio, and saves sample frames and a report in a new
`state/youtube-video-verification-*` directory. The v3 verifier is separate.
The v5 and v6 workflows add target-duration narration pacing. The target and story
verifiers check those respective workflows. For a different workflow, use its
checkpoint identity in a separate verifier copy.

## Publishing and review

The YouTube integration was checked with a fake private upload and a read-only
channel request using the existing authorization. No real video was uploaded.
The token file is not rewritten by the verification utility. No other platform
is called. Any actual upload or public release requires the applicable approval.

Automated QA checks integrity and lineage and returns `review_required`. Review
the narration, captions, visuals, source rights and editorial quality before
publication. Visuals are locally generated illustrations with limited variation.
Narration uses the installed Windows voice and the sound bed is synthesized
locally. These limitations should be considered before release.

## Preservation

Source changes have timestamped, SHA-256-verified backups under `backups`.
The original workflow checkpoints and failed runs are retained. Production
artifacts are written into new workflow-specific directories under the linked
project's `state/youtube_production` folder. Video renders and manifests are
never overwritten by the local production path.
