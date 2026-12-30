import json
from contextlib import closing
import youtube_autonomous_team as loop
found=loop.sources.discover()
with closing(loop.db()) as c:
 ids=loop.select(c,found['matches'],loop.choose_angle(c))
 print(json.dumps({'matched_catalog_events':len(found['matches']),
                   'fresh_unreserved_selection':ids,'checked_at':found['checked_at'],
                   'publishing_performed':False}))
