# Pine Memory · Live demo

[English slides](../submission/Pine-Memory-EN.pptx) · [PDF](../submission/Pine-Memory-EN.pdf) · [Launch on Mac](../submission/现场演示.command)

## Before the audience arrives

- Pick an everyday object, such as an earbud case. Ask permission before taking or showing photos. Keep faces, badges and private screens out of view. The camera stores records locally. Selected frames, live dialogue audio and relevant search text can go to ModelBest for processing.
- Save the first location before the one-minute pitch. Make sure the object and a nearby landmark are both visible. Check the name Pine used. Keep automatic photo display off.
- Switch the camera to English and test both phrases in the room. “Hello Pine” starts a conversation. For a direct save, point and say “Pine, remember this here” in one breath. If recognition is unreliable, use the tested touch controls. If needed, say the tested Chinese command “松果，帮我记住这个放在这里” and explain that it means “Pine, remember this here.” Do not promise a voice path you have not tested.
- In the Mac launcher, use option 5 to set the camera address. Select EN on the projection screen. Option 8 searches real records. Option 7 runs official OpenClaw on sample data. Option 6 runs an offline simulation. Say which one you are showing.

## One minute on stage

**0–12 seconds.** “Squirrels hide pinecones. I hide my earbuds from myself. Pine remembers the first spot. Who wants to pick the second?”

Point and say “Pine, remember this here” or use the tested touch path. Wait for the spoken confirmation. The first tone only means the camera heard the request.

**12–22 seconds.** “Now take the earbuds away. Can Pine still tell us the last two places we saw them?”

Ask OpenClaw, “Where did I leave my earbuds the last two times? Show me the photos.” Use the actual item name.

**22–42 seconds.** “Watch what OpenClaw does with the first photo number. It can use that number to look further back. Which spot do you remember?”

Show the tool calls. Point to the matching photo number in the second call’s `before` field. If there was only one call, use the comparison control to request the earlier record and explain that you did so.

**42–55 seconds.** “Here are the two photos, with the time and place. We know the earbuds have moved because you just picked them up.”

Open only the photos you have permission to show. If the search runs long, skip the closing poster and let the result speak for itself.

**55–60 seconds.** “That’s Pine Memory. Point when you put something down. Ask when you forget. Come try it with something from your pocket.”

## Two more minutes with judges

- **What does OpenClaw decide?** It selects a tool, chooses which objects to search for and can use an earlier result to make a follow-up call. Show the actual calls. A checklist can distinguish photo evidence, spoken notes, ambiguous names and missing records.
- **Can it write back?** In option 10, show the separate test database on the camera. OpenClaw drafts a note. The user confirms it, then a fresh connection verifies the saved record. Ask where the object is again. The usual live screen stays read-only.
- **How fast is it?** One warm Chinese replay on version 6.2.2 saved a record 2.26 seconds after the final word. This excludes playback and desktop search. In English sample runs, a two-step OpenClaw search took 20.1 seconds end to end. A single call for three items took 18.2 seconds. Allow extra time for the venue network.
- **What if the network fails?** Switch to option 6 or play the prepared sample clip with option 11. Explain the switch. Slides 3–5 show real English OpenClaw queries on sample records. Slides 6–7 explain the earlier Chinese write-back tests in English.
