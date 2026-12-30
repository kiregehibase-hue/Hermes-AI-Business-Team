"""Render a short original, local-only audiovisual smoke test."""
from pathlib import Path
from datetime import datetime,timezone
from integrations.youtube_local_render import render,digest
root=Path(__file__).resolve().parent/'state'
folder=root/('local-render-smoke-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
video,subs,meta=render([
 'The receiver lit up as the station crossed the dark edge of Earth.',
 'Mara pressed record and waited for the signal to return.'
],folder,'local-render-smoke')
print('VIDEO',video,'SHA256',digest(video),'SUBTITLES',subs,'METADATA',meta)
