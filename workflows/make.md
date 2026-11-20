# The make job

A video from a script or a brief, with no footage of the person's own: a narrated `story`, or a `promo` led by a track. The plan has no camera. Its clock is the narration's words or the track's beats. Its picture is cutaways back to back with the kit's graphics among them. Every command below runs as `cutroom VERB`; `DIR` is the project's folder and `DIR/clips/ID/` the video's.

1. **The brief.** `cutroom doctor`, then `cutroom brief DIR --for "<who watches>" --where shorts,reels --script script.txt`. A script with no recording gives `story`; a song with no recording gives `promo`. Read the profile's column in `references/audiences.md` (`cutroom profiles` prints it): length, pace, captions, B-roll, voice and bed.

2. **The script as lines.** Write `DIR/clips/ID/plan.json` with `"job": "make"`, the profile, `"spine": "voice"` and `voice.script`: one or two sentences a line, each with an `id` and the `pause` after it where it differs from the narrator's 0.3 s. A pause and the quiet at the edges of its lines make one silence, which stays under the 0.4 s every feed profile calls dead. Numbers are written as they are said and names go in `voice.names`. The claim or the number is in the first sentence. Read `references/voice.md`.

3. **The draft voice.** `cutroom voice DIR/clips/ID --draft` speaks every line with the Mac's own voice and writes `voice.wav`, `voice.words.json` and `voice.transcript.txt`, whose `[#index]` numbers every word. The edit is `[{"words": [0, LAST], "keepPauses": true}]`: the narration sets its own pauses.

4. **The slots and `shows`.** For each line, mark what a camera could show: a place, an object, an action, a time in history. A number gets a graphic and abstract words get none. Write each slot's `shows` in the words someone who uploaded the picture would tag it with. Add two other ways to ask (`also`). Under `story` the cutaways run wall to wall at 2 to 4 s each, so a line of 6 s takes two. Read `references/broll.md`.

5. **Stock search.** `cutroom stock search "<shows>" --dir DIR --sources openverse,archive,nasa --n 20`, two to five searches a slot. Pexels, Pixabay and Coverr need a key: `cutroom keys DIR` prints the `hydra vault run` prefix that hands it over. Without one the search ends with exit code 3 and the `hydra key` line. One look for the whole video: the same kind of picture, camera and light. Read `references/broll.md`, The stock sources.

6. **Sheet, frames and get.** `cutroom stock sheet DIR/stock/<search>.json` and look at the sheet. For a video, `cutroom stock frames ID --dir DIR` and choose the in-point where its motion has begun. A picture of a named thing must be that thing; no logo, no watermark, no recognisable face on a line about something bad. `cutroom stock get ID --dir DIR` fetches it and writes its line in `DIR/credits.json`. A still fills the 9:16 frame at no more than twice its size, so it is at least 960 px tall.

7. **The plan.** Write `broll`: each cutaway's `at` is the word it shows (`"#26"`, or `"#57-0.35"` to start on the pause before it), with no `for`, so it runs to the next one's start and a new voice moves every cut. The first starts at frame 0 and the last runs to the end. A cutaway may be a kit component (`"graphic": "Slam"`); a graphic of the project's own is a file named in `components`. Then `cutroom plan DIR/clips/ID/plan.json`: it passes when every cutaway is within a second of its word, 2 to 4 s long and ends between words, the picture is never empty, the length is in the band, every caption page holds one to three words (`captions.breaks` splits a page) and no silence between two words of the narration runs 0.4 s. Read `references/plan.md` and `references/graphics.md`.

8. **Stills.** `cutroom stills DIR/clips/ID/plan.json 0,4,10,20` draws frames at those seconds. Look at each: the layer on frame 0, each cutaway's crop and the captions over it.

9. **The real voice.** With the prefix `cutroom keys DIR` prints, `hydra vault run ELEVENLABS_API_KEY -- cutroom voice DIR/clips/ID` speaks each line with the narrator in `voice.narrator` (chosen with `cutroom voice find "<how it should sound>"`) and checks each line by transcribing it. Lines are kept by their content, so a second run costs nothing. Then `cutroom plan` again: the plan as written stays, only its resolved times move. Every rule must still pass. Read `references/voice.md`.

10. **Titles.** Write `DIR/clips/ID/titles.json`, about twelve candidates in six families, the layer among them, each with the word range it `pays`. `cutroom titles DIR/clips/ID` checks them and `--keep a,b,c` writes three into the plan's `titles`. The passing `layer` line goes into the plan as `layer.text`: the title line on frame 0. Read `references/titles.md`.

11. **Render.** `df -h /System/Volumes/Data` first: a render needs about 5 GB free. `cutroom render DIR/clips/ID/plan.json --formats 9x16 --concurrency 2`. A bed burns in only as the person's own file or one made for the account (`music.licence`); with neither the video goes out with the voice alone and the post names a sound to add in the app. Read `references/music.md`.

12. **Check.** `cutroom check DIR/clips/ID --format 9x16`: the opening report and the cut report under the profile, the contact sheet and the middle-frame sheet of the cutaways (`renders/ID-9x16.broll.jpg`). Look at the sheet: each cutaway must show its `shows`. Transcribe the render (`cutroom words`) and compare it with the script. Read `references/review.md`.

13. **Package.** `cutroom package DIR` writes the export with `credits.txt`, a line for every fetched file the video uses, the credits a licence requires in the post and the row, which says `"voice": "synthetic"` so whoever posts sets the platform's label for a made voice.

A track as the spine (`promo`): `cutroom music beats track.wav`, then `"spine": "music"`, `music.file`, `music.beats` and `music.licence`, the edit `[{"beats": [1, 65]}]` from a bar line to a bar line, every cutaway on a beat anchor (`"b17"`) and the video's end on a bar line or on the track's peak. Read `references/music.md`.
