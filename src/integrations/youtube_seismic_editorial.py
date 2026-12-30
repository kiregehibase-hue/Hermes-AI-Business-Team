"""Data-dependent editorial analysis for original seismic comparisons."""
import re
from integrations import youtube_autonomy_sources as source

def number(v):return f'{float(v):g}'
def ranking(events,key,unit):
 values=[float(e['checks'][key]) for e in events]
 lo,hi=min(values),max(values)
 low=[str(i+1) for i,v in enumerate(values) if v==lo]
 high=[str(i+1) for i,v in enumerate(values) if v==hi]
 if lo==hi:return f'All three pairs have the same recorded {unit} difference, {number(lo)}.'
 return (f'The smallest {unit} difference belongs to event {", ".join(low)} at {number(lo)}. '
         f'The largest belongs to event {", ".join(high)} at {number(hi)}. '
         f'The span between those differences is {number(hi-lo)}.')
def magnitude_rank(events):
 values=[float(e['usgs']['mag']) for e in events];lo,hi=min(values),max(values)
 if lo==hi:return f'All three USGS magnitudes are {number(lo)}.'
 high=', '.join(str(i+1) for i,v in enumerate(values) if v==hi)
 low=', '.join(str(i+1) for i,v in enumerate(values) if v==lo)
 return f'Event {high} has the highest USGS value, {number(hi)}. Event {low} has the lowest, {number(lo)}. Their numerical spread is {number(hi-lo)}.'
def generate(events,angle):
 if angle not in ('magnitude','location'):raise ValueError('Invalid angle')
 if angle=='magnitude':
  intro=('What changes when two earthquake catalogs assign magnitudes to the same event? '
   'We matched three reviewed USGS entries to EMSC authored solutions. First compare the numbers, then look at the location and timing differences. '
   'A match is a useful starting point. It does not tell us that the agencies used entirely separate observations.')
 else:
  intro=('How close are two catalog positions for the same earthquake? This comparison plots three matched USGS and EMSC solutions. '
   'The chart measures separation between the listed coordinates. It cannot tell us which position is closer to the true origin. '
   'For that we would need evidence beyond these two catalog entries.')
 parts=[intro]
 for i,e in enumerate(events):
  a,b,c=e['usgs'],e['emsc'],e['checks'];place=a['place'];t=source.stamp(a['time']).strftime('%d %B %Y at %H:%M:%S UTC')
  lat=f"{abs(a['lat']):.2f} degrees {'north' if a['lat']>=0 else 'south'}"
  lon=f"{abs(a['lon']):.2f} degrees {'east' if a['lon']>=0 else 'west'}"
  am,bm=number(a['mag']),number(b['mag']);mt=a.get('mag_type') or 'unspecified';nt=b.get('mag_type') or 'unspecified'
  if i==0:
   p=(f'Begin with {place}. The USGS origin is listed on {t}, at {lat} and {lon}. '
      f'USGS gives magnitude {am}, type {mt}. EMSC gives {bm}, type {nt}. '
      f'The catalog positions are {number(c["distance_km"])} kilometres apart and the origin times differ by {number(c["time_difference_seconds"])} seconds.')
  elif i==1:
   p=(f'The second pair is {place}, dated {t}. Its USGS position is {lat}, {lon}. '
      f'Here the USGS magnitude is {am} and the EMSC magnitude is {bm}. '
      f'The separation is {number(c["distance_km"])} kilometres. Compare that with the first pair before treating either distance as a measure of earthquake size.')
  else:
   p=(f'For the final pair, {place}, the USGS time is {t}. Its coordinates are {lat} and {lon}. '
      f'The reported magnitudes are {am} from USGS and {bm} from EMSC. '
      f'The position difference is {number(c["distance_km"])} kilometres, with a time difference of {number(c["time_difference_seconds"])} seconds.')
  parts.append(p)
 if angle=='magnitude':
  analysis=(magnitude_rank(events)+' The cyan bars are USGS and the gold bars are EMSC, using one scale. '+
            ranking(events,'magnitude_difference','magnitude')+
            ' Read the magnitude types alongside the numbers. Different magnitude types can limit a direct comparison.')
 else:
  analysis=(ranking(events,'distance_km','location')+' The chart uses one distance scale for all three pairs. '+
            ranking(events,'time_difference_seconds','origin time')+
            ' The closest locations need not be the closest origin times. These are separate checks.')
 # Derive a distinct, inspectable observation from the three event locations.
 pairs=[(source.distance(events[i]['usgs'],events[j]['usgs']),i+1,j+1)
        for i in range(3) for j in range(i+1,3)]
 nearest=min(pairs);farthest=max(pairs)
 times=[source.stamp(e['usgs']['time']) for e in events]
 hours=(max(times)-min(times)).total_seconds()/3600
 analysis+=(f' Among the USGS positions, events {nearest[1]} and {nearest[2]} are '
            f'{nearest[0]:.0f} kilometres apart. Events {farthest[1]} and {farthest[2]} '
            f'are {farthest[0]:.0f} kilometres apart. The listed origins span '
            f'{hours:.1f} hours. Those distances compare different events, while the '
            f'catalog differences compare two solutions for one event.')
 parts.append(analysis)
 parts.append('The matching rule allowed up to thirty five seconds in origin time, eighty kilometres in position, and four tenths in the listed magnitude. '
              'We required a reviewed USGS entry and an EMSC authored solution. Shared station observations remain possible. '
              'The source links in the description let you inspect the catalog records. Estimates can change as the catalogs are revised.')
 return parts

def revise(parts):
 return [p.replace('These are separate checks.','Keep the time and position checks separate.').replace(
  'The source links in the description let you inspect the catalog records.',
  'Use the source links in the description to inspect the catalog records.').replace(
  'A match is a useful starting point.','A match gives us a pair to examine.') for p in parts]

def shingles(parts,n=5):
 words=re.findall(r'[a-z]+|\d+(?:\.\d+)?',' '.join(parts).lower())
 return {tuple(words[i:i+n]) for i in range(max(0,len(words)-n+1))}
def similarity(a,b):
 x,y=shingles(a),shingles(b)
 return len(x&y)/len(x|y) if x or y else 1.0
