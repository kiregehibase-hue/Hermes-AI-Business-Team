"""Verify platform exports locally. Does not access credentials or APIs."""
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
import json
import hermes_daily_distribution as dist
import youtube_autonomous_team as loop
from integrations import youtube_background_music as music

def main():
    source_report=loop.ROOT/'state/hermes-distribution-acceptance/20261227T143658119076Z/acceptance.json'
    source=Path(json.loads(source_report.read_text(encoding='utf-8'))['video'])
    music.verified_record(source)
    root=loop.ROOT/'state/hermes-distribution-acceptance'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root.mkdir(parents=True,exist_ok=False)
    result={}
    with patch.object(dist,'BASE',root):
        for platform in ('instagram','facebook','linkedin'):
            item=dist.prepare_platform_asset(platform,{'video':str(source)})
            output=Path(item['video'])
            assert output.is_file()
            assert dist.prepare_platform_asset(platform,{'video':str(source)})['video']==str(output)
            result[platform]=json.loads((output.parent/'export.json').read_text(encoding='utf-8'))
    result['published']=False
    (root/'acceptance.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'evidence':str(root/'acceptance.json'),'platforms':list(result)[:-1],'published':False}))

if __name__=='__main__':
    main()
