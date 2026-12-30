# Hermes content distribution

The existing **Hermes YouTube Autonomous Team** Windows task runs
`youtube_autonomous_team.py --tick` every 30 minutes in the logged-in session.
The dispatcher reuses the original research, editorial, rendering, music,
checkpoint and YouTube upload code. It targets up to three long videos and five
derived vertical Shorts per local day. It processes work sequentially and checks
CPU, memory and disk before production. GPU availability is reported when
`nvidia-smi` is available. The CPU renderer does not require a GPU.
Production pauses below 1 GiB available RAM, below 5 GiB free disk, above
85% CPU, or when Windows resource measurements are unavailable.

The task cannot run while the PC is off or asleep. A target shortfall can result
from insufficient independently matched events, resource limits, or QA failures.
The existing two-day YouTube publication interval remains in force across both
formats. This limits publishing frequency even when more videos are produced.

## State and recovery

* `state/content-distribution/dashboard.html` shows daily production, publication
  state, alerts and authorized YouTube analytics.
* `state/content-distribution/distribution.db` holds canonical records, platform
  variants, publications and daily reports. Existing YouTube and task databases
  remain authoritative for their original workflows.
* Completed Shorts retain the video, captions, cover, original music and license
  sidecar in `state/youtube-autonomy/distribution-shorts`.
* The existing YouTube resumable-upload ledger queries the server for the
  committed offset. An unknown outcome blocks additional uploads until reconciled.
  Interrupted local renders reuse a validated completed bundle when present.
* Optional platform mutations persist an intent before sending. An interrupted
  mutation is held for reconciliation and never blindly repeated. Temporary
  failures use bounded retries. Review the dashboard and platform account before
  resolving an uncertain record. Do not clear ledgers or delete checkpoints.

## Account authorization

Only the existing YouTube channel is enabled. The optional account list in
`config/hermes-distribution-authorization.json` starts empty. No other platform
is contacted until an explicitly approved account is configured with its exact
identifier, approval timestamp and required scopes. A grant is not a substitute
for the platform's app review or account permissions. Access tokens belong in
Windows Credential Manager, never in JSON, logs or shell arguments.

After explicit authorization and obtaining an official access token, use the
following command to store it through a hidden prompt.

```powershell
Set-Location "$env:LOCALAPPDATA\hermes-business-team"
.\.venv\Scripts\python.exe hermes_credentials.py store instagram ACCOUNT_ID
```

The same command supports `facebook` and `linkedin`. Configure only the
authorized account in the JSON file, with `platform`, `account`, `enabled`,
`approved_at` and `scopes`. An optional timezone-aware ISO timestamp in
`not_before` delays local dispatch for that account. Do not put tokens in the file. Obtain fresh tokens
through the platform's official authorization flow when they expire. Automatic
OAuth consent and refresh are not implemented. The coordinator checks account
identity and uses platform-specific exports. No comments or messages are sent.

## Platform status

| Platform | Integration and restrictions |
| --- | --- |
| YouTube | Existing authorized resumable publisher and channel identity checks. Public status is verified through the API. |
| Instagram | Professional account Reels via the Facebook Login publishing API. Requires `instagram_basic`, `instagram_content_publish`, and `pages_read_engagement`. Local upload, container status and publication verification are implemented. |
| Facebook | Page Reels via the official video API. Requires `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts` with an appropriate Page token and role. |
| LinkedIn | Organization video posts using the Videos and Posts APIs. Requires organization authorization, relevant admin role, `w_organization_social` and `r_organization_social`. Personal posts are not implemented. API version is pinned to 202609 and must be maintained as versions sunset. |
| TikTok | Protocol fixture exists, but live publishing is blocked. TikTok's content-sharing guidelines disallow internal-only upload utilities for accounts managed by the developer's team. A compliant reviewed creator-facing product and required consent would be needed. |
| X | Live API requests are blocked because the official API uses paid usage. No billing or paid fallback is enabled. |

Official references

* [YouTube resumable uploads](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol)
* [Instagram content publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
* [Facebook Reels publishing](https://developers.facebook.com/documentation/video-api/guides/reels-publishing)
* [LinkedIn Videos API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/videos-api)
* [LinkedIn Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api)
* [TikTok content sharing guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines)
* [X API pricing](https://docs.x.com/x-api/getting-started/pricing)

## Verification and limits

Tests use local fixtures and mock HTTP transports. No test content is published.
Instagram, Facebook and LinkedIn have not been verified against live authorized
accounts. The existing YouTube analytics API reports estimated revenue when
available. Settled actual revenue is unavailable and is never inferred. Analytics
watch time does not establish monetization eligibility. Check YouTube Studio for
valid public watch hours and the January 2027 monetization targets.

The implementation adds no paid dependencies. It reuses Python's standard
library, the installed FFmpeg build and existing Google integration. FFmpeg's
license depends on the installed build configuration. Inspect it with
`ffmpeg -L`. The installed build reports GPL version 3 or later. The existing
YouTube environment reports Apache 2.0 for google-api-python-client 2.202.0,
google-auth 2.63.1 and google-auth-httplib2 0.4.4, and MIT for httplib2 0.32.1.
Both environments passed `pip check`. No root license file was found in either
project during inspection. This is not a comprehensive vulnerability audit.
Music is generated locally from original procedural synthesis and
each track carries its own license and hash. No commercial recordings are fetched.
