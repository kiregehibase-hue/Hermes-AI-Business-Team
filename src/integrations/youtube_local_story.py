"""Original local story profile and deterministic editorial checks for the RaW pilot."""
import re

SCENES = (
("The silence", """The last sound Mara heard from Earth was a kettle coming to the boil. Someone had left the microphone open in the kitchen beneath the old observatory. Then the carrier dropped, and the blue curve below her station went dark. For nineteen months she had kept that recording on a switch beside the door. She never played it. She liked knowing that somewhere in the machine there was still a room where somebody had expected to make tea. On the twentieth month, a light appeared on the receiver. It was not the emergency channel. It was the channel her mother had used to send music to the station during night shifts. Three soft pulses crossed the screen, followed by a gap long enough for Mara to hear her own breathing. She reached for the volume. The pulses came again, and this time a fourth answered from somewhere below."""),
("A frequency for home", """Mara turned the receiver down until the station seemed quiet again. She knew the shape of the first three pulses. They were the opening of a tune her mother used to hum while repairing the observatory roof. But the fourth pulse fell on a note nobody in the family could sing. She checked the antenna bearing twice. It pointed toward the southern edge of the Pacific, where the clouds still moved over an ocean without lights. The station had enough power for six more orbits before it would have to turn away from the sun and sleep. She opened a blank log and wrote down the time, the bearing, and the only sentence she could trust herself to write. There is something down there. Then she copied the recording to the little portable player she carried in her pocket, as if a second copy could make the sound less impossible."""),
("The listening room", """The observatory had a listening room above the kitchen. Mara remembered its walls covered in mismatched acoustic panels, each one cut from a different coat of felt. Her mother said a room should be quiet enough to hear the mistakes in a song. On the station Mara had made her own version inside the empty supply cupboard. She closed the door, put on the headphones, and slowed the signal. Beneath the pulses she heard a faint rustle like a hand turning a page. She moved the cursor back. The rustle returned at exactly the same point. It was part of the transmission. She had been listening for a voice and almost missed the sound of someone choosing what to say. She wrote the rhythm on the wall in grease pencil. Four marks, a space, four more. For the first time in months she left the cupboard door open."""),
("The archive", """The station archive held recordings from the observatory, catalogued by date and instrument. Mara searched for the rhythm and found a folder with no name. Inside were hundreds of small performances, each recorded by a different visitor to the listening room. A child tapped a spoon against a glass. A mechanic whistled through a broken tooth. Someone played a violin with the windows open, and traffic passed behind the melody. Mara listened until she reached a recording of her mother explaining the machine they had built together. It was meant to send a message through storms, she said. Not a warning and not a command. Just enough of a pattern that a listener could recognize another person trying to reach them. Mara paused the recording before the end. She remembered the machine standing beside the kitchen door, wrapped in a towel to keep the dust out."""),
("The missing measure", """She played the new signal against the archive. The first three pulses matched an old recording, but the fourth had been assembled from a dozen different sounds. Mara heard the spoon, the whistle, the violin, and a door closing gently. The machine on Earth was making a new arrangement from the voices it had been given. That discovery should have comforted her. Instead she felt the sharp loneliness of realizing that a beautiful thing could continue without anyone left to hear it. She wanted the signal to be a person. She wanted to turn the antenna toward the ocean and hear somebody ask whether she had eaten. She let the recording run to its end. After the final pulse there was a long silence, and then the pattern began again. The machine was waiting for an answer it had no way to imagine."""),
("A difficult choice", """The transmitter could reach the surface once before the station entered shadow. Sending would take the power reserved for the heater in the sleeping compartment. Mara laid the portable player on the desk and looked at the small white switch beside the door. The kettle recording was still there. She could spend the charge keeping herself warm, or she could use it to send a sound back to the machine. She thought about what her mother had said in the archive. A listener did not need a perfect message. A listener needed to know that someone had tried. She opened the cupboard and took the grease pencil from the wall. On the back of a supply label she drew the rhythm again, leaving room at the end for an answer. Then she turned off the heater and connected the portable player to the transmitter."""),
("The answer", """She did not send the kettle. That recording belonged to the kitchen and the people who had lived there. Instead she recorded the sound of her own hand tapping the desk, four uneven taps followed by a pause. She added the faint click of the cupboard latch and the soft scrape of the pencil against the wall. The transmitter drew a narrow line of light across the console. When it went dark, the station was already entering shadow. Mara wrapped herself in the emergency blanket and waited beside the receiver. Nothing happened for a long time. She could see her breath at the edge of the lamp. Then a pulse rose out of the noise, followed by the scrape of a pencil. The machine had taken her answer apart and placed it among the other sounds. It had made room for her in the pattern."""),
("A room for tomorrow", """The next orbit brought sunlight back to the panels. Heat returned slowly, first to the instrument casing and then to the air around her hands. Mara opened the archive and created a new folder. She named it Listening Room, Station Side. She put the signal inside with the time and the bearing, then added the recording of her answer. She made a copy for the surface machine and scheduled it for the next pass. There was no guarantee the machine would still be awake when the antenna came around. There was no guarantee anybody would ever find the archive. But the work of naming a thing and putting it somewhere safe felt different from the work of counting down. She moved the portable player from her pocket to the desk. For the first time in months, she made a plan that included tomorrow."""),
("The last signal", """On the following pass she listened without headphones. The receiver filled the little room with a pattern that had grown longer. The violin came through, then the glass, then the careful uneven taps she had made with her hand. The sound was not a promise that the world would return to what it had been. It was a record of people trying to reach one another, carried by a machine that had kept listening after the room went dark. Mara stayed at the desk until the antenna passed beyond the ocean. Before the signal faded, she pressed record. In the silence that followed, she heard the station fan turn and the familiar click of the relay. She added those sounds to the archive too. If someone ever came looking, they would know that Earth had not fallen silent all at once. Someone had answered."""),
)

def assemble():
    headings = ["HOOK", "INTRODUCTION", "MAIN CONTENT", "THE ARCHIVE", "THE MYSTERY",
                "THE CHOICE", "THE ANSWER", "IMPORTANT INSIGHTS", "CONCLUSION"]
    parts = []
    for index, ((title, narration), heading) in enumerate(zip(SCENES, headings)):
        parts.append("## " + heading + "\n\n" + narration)
    parts.append("## OUTRO / CTA\n\nWhat would you have sent back? Share your answer in the comments.")
    return "\n\n".join(parts) + "\n"

def analyze(script, research_context=None):
    """Deterministic editorial checks. Scores describe structure only."""
    words = re.findall(r"\b[\w’'-]+\b", script)
    headings = re.findall(r"^## .+$", script, re.M)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", script) if p.strip() and not p.startswith("#")]
    repeated = [paragraphs[i][:90] for i in range(1, len(paragraphs)) if paragraphs[i] == paragraphs[i-1]]
    checks = {"hook": bool(headings and headings[0] == "## HOOK"),
              "retention": len(paragraphs) >= 5, "storytelling": "## CONCLUSION" in headings,
              "clarity": bool(words) and all(len(p) < 2500 for p in paragraphs),
              "originality": not repeated, "cta": "## OUTRO / CTA" in headings}
    scores = {k: 100 if v else 50 for k,v in checks.items()}
    issues = [k for k,v in checks.items() if not v]
    return {"overall_score": sum(scores.values()) / len(scores), "category_scores": scores,
            "verdict": "NEEDS_REVISION" if issues else "PASS",
            "strengths": [k for k,v in checks.items() if v], "weaknesses": issues,
            "factual_claims_to_verify": ["Fictional narrative. Review any factual background before publication."],
            "repetition_issues": repeated, "retention_improvements": [],
            "recommended_changes": issues,
            "summary": "Local structural checks only. Editorial judgment and source verification remain pending."}

def revise(script, report):
    """Remove adjacent duplicate paragraphs and trailing whitespace without inventing content."""
    parts = re.split(r"\n\s*\n", script.strip())
    clean = []
    for part in parts:
        part = "\n".join(line.rstrip() for line in part.strip().splitlines())
        if not clean or part != clean[-1]:
            clean.append(part)
    return "\n\n".join(clean) + "\n"
