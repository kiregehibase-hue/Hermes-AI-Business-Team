"""Refresh the local distribution report without making external requests."""
from contextlib import closing
import json
import hermes_daily_distribution as dist
import youtube_autonomous_team as loop

def main():
    with loop.exclusive(), closing(loop.db()) as legacy, closing(dist.connect()) as ledger:
        dist.sync_legacy_states(legacy,ledger,loop.cfg()['channel_id'])
        resources=dist.resources()
        reasons=[resources['pause_reason']] if resources['pause_reason'] else []
        data=dist.report(legacy,ledger,resources,reasons)
        print(json.dumps({'dashboard':str(dist.BASE/'dashboard.html'),
                          'completed_today':data['completed_today'],
                          'published_by_platform':data['published_by_platform'],
                          'reasons':reasons}))

if __name__=='__main__':
    main()
