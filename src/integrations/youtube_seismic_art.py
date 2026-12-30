"""Original charts from verified catalog records. No external artwork."""
import struct,zlib
from integrations.youtube_artwork import _GLYPHS

def chart(events,index,angle="magnitude"):
 w,h=1280,720;buf=bytearray(w*h*3)
 def rect(x,y,ww,hh,c):
  x0=max(0,int(x));x1=min(w,int(x+ww))
  if x0>=x1:return
  row=bytes(c)*(x1-x0)
  for yy in range(max(0,int(y)),min(h,int(y+hh))):
   pos=(yy*w+x0)*3;buf[pos:pos+len(row)]=row
 def text(t,x,y,scale=3,color=(235,242,250)):
  t=str(t).upper()
  for i,ch in enumerate(t[:55]):
   for r in range(7):
    glyph=_GLYPHS.get(ch)
    if not glyph:continue
    bits=int(glyph[r*2:r*2+2],16)
    for col in range(5):
     if bits & (1<<(4-col)):rect(x+(i*6+col)*scale,y+r*scale,scale,scale,color)
 for y in range(h):rect(0,y,w,1,(10+y//70,21+y//50,36+y//38))
 grid=(35,57,76);cyan=(71,207,211);gold=(255,186,80);white=(235,242,250)
 rect(40,38,7,58,cyan);text('EARTH SIGNALS',65,45,5);text('OPEN SEISMIC DATA',65,92,2,cyan)
 if index==0:
  x0,y0,ww,hh=80,165,1120,440
  for x in range(x0,x0+ww+1,ww//12):rect(x,y0,2,hh,grid)
  for y in range(y0,y0+hh+1,hh//6):rect(x0,y,ww,2,grid)
  for i,record in enumerate(events):
   e=record['usgs']
   x=x0+(e['lon']+180)/360*ww;y=y0+(90-e['lat'])/180*hh
   rect(x-8,y-8,16,16,gold);text(str(i+1),x+12,y-10,3,white)
  text('LATITUDE AND LONGITUDE',85,635,3,cyan)
 elif 1<=index<=3:
  e=events[index-1];a=e['usgs'];b=e['emsc']
  text('EVENT '+str(index),75,155,5,gold)
  text(a['place'][:35],75,220,4)
  text('USGS M '+str(a['mag']),75,310,5,cyan)
  text('EMSC M '+str(b['mag']),75,380,5,gold)
  text(a['time'][:19].replace('T',' '),75,470,3)
  text('UTC USGS ORIGIN',75,510,2,cyan)
  text('CATALOG DIFFERENCE '+str(e['checks']['distance_km'])+' KM',75,580,3)
 elif index==4 and angle=='location':
  text('LOCATION SEPARATION',75,155,5)
  for i,e in enumerate(events):
   y=255+i*110;text('EVENT '+str(i+1),75,y,3)
   v=e['checks']['distance_km'];rect(340,y,int(v*8),22,cyan);text(str(v)+' KM',350+int(v*8),y+30,3,gold)
  text('GREAT CIRCLE DISTANCE',75,635,3,cyan)
 elif index==4:
  text('MAGNITUDE ESTIMATES',75,155,5)
  for i,e in enumerate(events):
   y=245+i*120;text('EVENT '+str(i+1),75,y,3)
   for j,(name,c) in enumerate((('usgs',cyan),('emsc',gold))):
    v=e[name]['mag'];rect(320,y+j*32,int(v*105),20,c)
    text(str(v),330+int(v*105),y+j*32,2)
  text('CYAN USGS   GOLD EMSC',75,635,3)
 else:
  text('CATALOG MATCH CHECKS',75,155,5)
  for i,e in enumerate(events):
   y=250+i*105;c=e['checks']
   text('EVENT '+str(i+1),75,y,3,gold)
   text(str(c['time_difference_seconds'])+' S',330,y,3,cyan)
   text(str(c['distance_km'])+' KM',590,y,3,cyan)
   text('DM '+str(c['magnitude_difference']),910,y,3,cyan)
  text('TIME LOCATION MAGNITUDE',75,635,3)
 def chunk(t,d):return struct.pack('!I',len(d))+t+d+struct.pack('!I',zlib.crc32(t+d)&0xffffffff)
 raw=b''.join(b'\0'+buf[y*w*3:(y+1)*w*3] for y in range(h))
 return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',w,h,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw,6))+chunk(b'IEND',b'')
def thumbnail(title):
 # Reuse the existing original local raster renderer.
 from integrations.youtube_artwork import render_thumbnail
 return render_thumbnail(title,title)[0]
