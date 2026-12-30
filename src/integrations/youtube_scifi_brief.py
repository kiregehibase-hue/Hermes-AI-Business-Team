"""Generate an original fictional narrative from a bounded creative brief."""
import re
FIELDS=('title','protagonist','setting','signal','keepsake','resource')

def validate_brief(brief):
 if not isinstance(brief,dict) or set(brief)!=set(FIELDS):raise ValueError('Creative brief fields are invalid.')
 clean={}
 for field in FIELDS:
  value=brief[field]
  if not isinstance(value,str) or not 2<=len(value.strip())<=80 or not re.fullmatch(r"[\w ,’'-]+",value.strip(),re.UNICODE):
   raise ValueError('Invalid creative brief field: '+field)
  clean[field]=value.strip()
 return clean

def generate(brief):
 b=validate_brief(brief)
 n=b['protagonist'];place=b['setting'];signal=b['signal'];item=b['keepsake'];resource=b['resource']
 scenes=[
 f"""At {place}, the receiver had been silent for so long that {n} had begun to think of silence as a piece of equipment. It had a switch, a serial number, and a maintenance interval. Then came {signal}. The sound stopped before the little needle on the console could settle. {n} waited with one hand above the controls, unwilling to touch anything that might make the sound disappear. There was a second sequence, quieter than the first. Somewhere beyond the window a white edge of sunlight moved across the dark. It was the same view as yesterday, and the day before that. The sound was different. {n} took a blank sheet from the drawer and wrote the time at the top, pressing hard enough to leave an impression on the sheet beneath it.""",
 f"""The receiver had three independent clocks. {n} checked each one against the others and found a small disagreement that had been there for weeks. It was tempting to call that disagreement an explanation. Instead, {n} disconnected the automatic filter and listened to the raw recording through a pair of uncomfortable headphones. There was a soft sound between the pulses, like fabric brushing against a microphone. The sound returned in exactly the same place when the recording was played again. A fault in the headphones would have moved with the cable. {n} wrote that observation down too. The page was beginning to look like a conversation conducted in short, cautious sentences. On the third playback, the pause at the end seemed longer than it had any right to be.""",
 f"""In the storage drawer lay {item}. It had traveled with {n} through every move, packed between manuals that nobody had opened since the station was built. The object carried no instructions and made no useful claim on the station's power. It was simply something that had survived the journey. {n} set it beside the receiver and remembered the person who had wrapped it for the trip, folding the paper twice at each corner. The memory arrived with an unexpected detail, the sound of a chair scraping across a floor. For a moment that ordinary sound seemed more important than the strange signal. Then the receiver sounded again, and {n} noticed that the scrape was there too, tucked beneath the sequence like a signature.""",
 f"""The station archive was organized by equipment, not by people. Finding a sound meant knowing which machine had recorded it, and the machines had changed names twice. {n} worked through the old index, opening entries one at a time. A ventilation test yielded a steady hum. A damaged maintenance recording yielded nothing but wind. In a folder of calibration sounds, {n} found a fragment that resembled the scrape. It was a chair, exactly as remembered, but recorded in a different room. The match was imperfect. That mattered. An imperfect match could be a coincidence, and coincidence was still a possibility. {n} kept both recordings and marked the difference in the margin. The clock above the desk advanced another minute while the room waited for a decision.""",
 f"""At last the pattern became clear enough for {n} to describe without listening. It began with {signal}, followed by a pause and a small collection of familiar noises. Each time the collection changed, though the beginning remained the same. Someone, or something, was selecting from a store of recordings. The thought should have made the mystery smaller. Instead it made the empty rooms of the station feel larger. {n} imagined a machine somewhere patiently choosing sounds for a listener it could not see. There was no proof of an intention behind the choice. There was only the pattern, the changing order, and the pause that followed. {n} took off the headphones and heard the station's ordinary machinery with a sudden, almost painful clarity.""",
 f"""The transmitter was available for one short interval before the station turned away from the distant source. Sending a reply would consume {resource}. The reserve meter was honest about that much. It offered no guidance about whether a reply would matter. {n} walked the length of the room, counting the steps between the console and the window. The decision would leave the station less comfortable for a while, and there was nobody nearby to ask for a second opinion. On the desk, {item} caught a narrow strip of light. {n} understood that keeping something safe could become a habit that left no room for using it. There was still time to prepare a message. There was still time to put the object away and let the interval pass.""",
 f"""{n} chose a sound that belonged to the station itself. A finger tapped the desk, stopped, and tapped again with an uneven rhythm. The microphone caught the small movement of a sleeve against the edge of the console. {n} listened to the recording once and resisted the urge to make the rhythm perfect. An answer could carry the shape of a person without carrying a name. The transmitter accepted the file and displayed a narrow bar of light. As the bar moved, the reserve meter fell toward its marked line. Then the console went quiet. {n} put both hands flat on the desk and waited. The interval closed. Beyond the window, the bright edge slipped away, leaving the familiar dark and the reflected outline of the room.""",
 f"""For a long while nothing came back. {n} checked the receiver, then the clocks, and finally the connection to the headphones. All three were working. It was possible that the message had gone nowhere. It was possible that the source had never been able to receive. {n} returned to the archive and opened a new entry, giving it a plain name that would make sense to anyone who found the station later. The entry included the original recording, the time of the reply, and the limits of what could be established. {n} added a photograph of {item} so that the entry would have a human point of reference. Just as the save indicator went dark, the receiver sounded. This time the uneven taps were part of the sequence.""",
 f"""The new recording played through the room. {n} could hear the sleeve brush the microphone, followed by the irregular little taps. The source had found a place for those sounds among its own. It was a small answer, and it settled none of the larger questions. {n} saved the recording without changing its volume or trimming the silence at the end. The station would turn again, and another listening interval would come. There would be work to do before then, including replenishing {resource} and checking the old clocks. {n} wrote those tasks on a fresh sheet and placed it beside the receiver. Then the object went back in its drawer, where it could be found again. The room was quiet. This time, {n} knew how to leave a space in the quiet for something that might arrive tomorrow."""
 ]
 headings=['HOOK','INTRODUCTION','MAIN CONTENT','THE ARCHIVE','THE MYSTERY','THE CHOICE','THE ANSWER','IMPORTANT INSIGHTS','CONCLUSION']
 return '\n\n'.join('## '+h+'\n\n'+s for h,s in zip(headings,scenes))+'\n\n## OUTRO / CTA\n\nWhat would you have sent back? Share your answer in the comments.\n'


def supported_request(req):
 if not isinstance(req,dict) or req.get('workflow')!='youtube_production' or req.get('content_mode')!='local_original_story':
  return False
 if req.get('target_duration_minutes')!=9 or str(req.get('output_language','')).casefold()!='english':
  return False
 topic=req.get('topic')
 if not isinstance(topic,str) or not 1<=len(topic.strip())<=500:return False
 if req.get('story_profile')=='last_signal_v1':return topic.startswith('THE LAST SIGNAL FROM EARTH:')
 if req.get('story_profile')=='scifi_brief_v1':
  try:validate_brief(req.get('story_brief'))
  except ValueError:return False
  return True
 return False


def revise(script,report):
 from integrations.youtube_local_story import revise as clean
 result=clean(script,report)
 for before,after in (
  ('The thought should have made the mystery smaller.','The explanation reduced the possibilities without making the room feel any less empty.'),
  ('The reserve meter was honest about that much.','The reserve meter showed exactly what a reply would cost.'),
  ('For a long while nothing came back.','For a long while nothing came back from the source.')):
  result=result.replace(before,after)
 return result
