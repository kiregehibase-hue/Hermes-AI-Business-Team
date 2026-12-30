# Hermes memory and recovery operations

The existing Windows task remains enabled at 30-minute intervals. Production
requires at least 1 GiB of available physical memory, 5 GiB of free workspace
disk, and a valid CPU measurement below the existing 85% limit. The worker
rechecks resources before starting long-form and Shorts renders. Below 256 MiB,
it also defers analytics requests and other subprocess-heavy work.

## What changed

* FFmpeg uses two decoding/encoding threads and one filter thread. Scene
  encodes remain sequential. Resolution, frame rate, CRF and QA thresholds
  remain unchanged.
* Audio QA decodes one stream at a time into process-owned temporary handles.
  It measures 100 ms blocks and preserves full-stream peak, silence, clipping,
  speech balance and music-correlation checks. Windows removes only these
  newly created temporary handles on close.
* Score WAV output is written in blocks. Existing clips, narration, sidecars,
  checkpoints and outputs are retained.
* New scene checkpoints bind the encoded clip hash to image, narration, timing
  and encoding profile. A retry can copy a matching verified scene from an
  earlier attempt. The final video and audio still pass the complete QA gates.
* Workflow, stage and subprocess timing and Windows working-set peaks are
  appended to each workflow's `media-resources.jsonl`. The dashboard summarizes
  them. Per-process peaks are not a simultaneous process-tree total.

## Evidence

The read-only QA benchmark used an existing 180.224-second local video. Legacy
and bounded QA returned identical results. The Python worker's peak working
set fell from 71.43 MiB to 26.67 MiB, and elapsed QA time was 25.405 seconds
versus 13.934 seconds in this single run. This is a QA benchmark, not a
measurement of full production capacity.

* [Benchmark](state/hermes-memory-benchmarks/20261227T151518341757Z/benchmark.json)
* [Memory snapshot](state/hermes-memory-diagnostics/20261227T152347979370Z.json)
* [Verified backup manifest](backups/hermes-memory-20261227T151032273572Z/manifest.json)

Windows reported 3.80 GiB of physical memory and 118 MiB available in the
second snapshot. Chrome, ChatGPT, Codex and Windows components had substantial
working sets. Shared pages mean working sets cannot be added as unique usage.
No unrelated processes were stopped.

## Operations

The queued workflow `auto-seismic-8350203bb1e6cfc946feaef7` remains eligible
for automatic resumption when resources permit. The scheduler preserves
YouTube authorization, publication gates and the existing publication cadence.
No test content is eligible for publishing. Full production and daily capacity
require a real completed run.

To inspect current memory without changing processes, run

```powershell
Set-Location "$env:LOCALAPPDATA\hermes-business-team"
.\.venv\Scripts\python.exe -B diagnose_hermes_memory.py
Get-ScheduledTask -TaskName 'Hermes YouTube Autonomous Team'
```

The isolated recovery fixture is a separate local smoke test. It refuses to run
below its own 384 MiB guard and never registers or publishes content.
