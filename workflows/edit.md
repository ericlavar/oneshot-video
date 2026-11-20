# The edit job

A whole recorded talk (a lecture, a keynote, a workshop, a panel) made into one finished long video, under the `lecture` profile. The job is to subtract and direct rather than select. The result should feel like a produced talk: nothing boring left in, always the best angle, clean sound, readable subtitles and a title sequence people remember.

`DIR` is the job's folder, which holds `brief.json` from `cutroom brief` (`SKILL.md`): with the cameras, the microphone and the screen recording as its sources and `--job edit` where the person asked for the whole talk. The plan is `DIR/edit.json`. Every command is a verb of `cutroom`.

## 1. Intake

Ask a person at the Mac only what the request and the brief leave open, in one AskUserQuestion call with the recommended option first. A session on a lane takes the recommendations and says so in its handover.

- **Tightness:** tight (sections that do not carry the argument go, typically 60 to 70 percent of the recording is kept; recommended); light (fillers and dead air only); a best-of of 35 to 45 minutes.
- **Section cuts:** propose them and ask (recommended); cut on the session's judgement and list them; none.
- **Subtitles:** sentence subtitles burned in (recommended); a rail with the spoken word lit; the .srt alone.
- **Extras:** an opening title behind the speaker, chapter titles, graphics on what is said, a teaser cold open (all recommended).
- **Hand-back:** Premiere Pro always; Final Cut Pro (`--to fcp`) where asked.

## 2. Ingest, transcribe, signals, track

```bash
cutroom ingest CAM1 CAM2 SCREEN.mp4 [RECORDER.wav] --project DIR [--slides deck.pdf]
cutroom words AUDIO --stream K --offset OFFSET --out DIR/transcript --context "..."
cutroom marks signals DIR/project.json --out DIR/signals.json
cutroom marks DIR
cutroom render track PICTURE --from A --to B --fps 3 --out DIR/track-close.json
```

- Hand `cutroom ingest` every file recorded at the event and look for siblings (the same folder, `~/Movies`, an editor's project). It picks the picture (the largest face at the highest resolution), the microphone (the best signal-to-noise of every audio stream), marks the screen recording and flags edited files.
- Transcribe from the microphone: AUDIO, K and OFFSET are `project.json`'s `audio`. The two transcribers agreed on 91 percent of the words from a lavalier against 84 from a phone in the room. `--context` names the talk, the people and the terms; read them off the deck.
- `cutroom marks signals` finds who speaks when (the speaker's microphone against the room, so the audience's questions come out as audience turns) and what the screen does (slide changes, busy stretches of a demo). `cutroom marks DIR` then marks where the room reacted.
- Tracking a 100-minute talk at 3 frames a second takes 15 to 25 minutes. Start it early, in the background. PICTURE is `project.json`'s `primary`; A and B span the talk.
- Loud breathing on a PA or a close lavalier: run `cutroom voice breaths` before planning and point `project.json`'s `audio.path` at its result (`references/longform.md`, Breaths).

## 3. The story pass

Read the whole transcript (or hand it to an agent with this page) and write `DIR/structure.json` (its schema is in `references/longform.md`): `talkStart` and `talkEnd`, the `chapters` (from the deck), the `proposedCuts` (each with its id, word range, what, why, minutes, whether it is recommended and an optional note for the screen), the `stumbles` (small ranges of restarts to cut), the `teaser` (three or four lines that stand alone, for a cold open), the `broll` (places where a graphic explains better than the camera, with word anchors) and the `fixes`.

Then ask: one AskUserQuestion, multiSelect, one option for each recommended section cut ("Cut: live demos (3.2 min)", with the reason as its description), up to four a question, asked twice if needed. Say the expected final length. A cut that is not ticked stays in. A removed demo or section with a reason gets a short note on screen at the cut ("Live demos removed for copyright reasons").

## 4. Plan, direct, grade

```bash
cutroom plan edit DIR --approve x01,x03 --teaser --title "A TALK'S TITLE" \
    --subtitle "Part one · Part two · Part three" --byline "Speaker Name · Event"
cutroom plan DIR/edit.json
cutroom render multicam DIR/edit.json
cutroom render grade DIR/edit.json --preview
```

- `cutroom plan edit` writes `DIR/edit.json` from the structure and the approved cuts, with the profile `brief.json` names (`--profile lecture` sets it): `"job": "edit"`, the edit as word ranges, the stumbles in `cut`, the chapters and the `overlays` (the opening title behind the speaker, a chapter title for each chapter, a note where an approved cut carries one and the graphics).
- `cutroom plan` resolves the word ranges to cut points and takes out fillers and pauses under the profile (`references/joins.md`).
- Fill each graphic's `props` in `edit.json` (`BigNumber`, `Timeline`, `Tokens`, `NextToken`, `Steps`; their props are in `references/longform.md`) with beats as word references (`"#5120"`), so every element lands on the word that names it. Only facts the speaker says or the deck shows.
- **The director** (`cutroom render multicam`) writes the shot list, `DIR/edit.shots.json`. The audience speaking takes the room camera. A title behind the speaker takes the speaker, never a slide. A slide appearing takes the screen recording for a sentence or two. The speaker walking out of the picture camera's frame takes the room camera. Otherwise speaker angles cycle (mostly wide, some medium, tight rarely) every 6 to 14 s on sentence ends. Cuts inside one shot alternate framings, so a filler cut reads as a change of camera. Override any range with `"angles": [{"from": "#i", "to": "#j", "angle": "screen"}]`.
- **The grade** (`cutroom render grade`) white-balances each camera on its neutral surfaces, then gives them one look (`--look natural`, `warm` or `punchy`). Read the before and after stills in `DIR/grade/`.

## 5. Preview, then render

```bash
df -h /System/Volumes/Data
cutroom render DIR/edit.json --preview 0-150 --concurrency 2   # the opening: the teaser, the title, the first chapter
cutroom render DIR/edit.json --concurrency 2                   # the whole talk, in the background: 30 to 60 minutes
```

Look at the preview before the full render. Every render keeps what did not change (shots, plates, mattes and overlays are kept by their content), so a fix after the full render costs only the changed parts and the last encode. It writes `DIR/out/<id>-full.mp4`, `<id>.srt` and `chapters.txt` (paste it into the YouTube description).

Burning subtitles in needs ffmpeg's `ass` filter. Where `cutroom doctor` warns that it is missing, either install `ffmpeg-full` as the warning says or write `"captions": {"burn": false}` in the plan: the subtitles then stay in the .srt beside the video and the render stops for nothing.

## 6. Hand it back

```bash
cutroom handback DIR/edit.json [--to fcp]
```

It writes `DIR/out/premiere/`: an FCP7 XML of every shot, cut and graphic on the original media, the cleaned voice on the camera's clock, the room microphone, chapter markers, the .srt, a .cube of the grade and a README. With `--to fcp` it writes the same timeline for Final Cut Pro beside it as `<id>.fcpxml`. DaVinci Resolve imports either file. Check it before handing over: no gaps or overlaps on V1 and A1, no clip past the end of its media. Say in the handover that the Final Cut and Resolve imports have not been confirmed in those editors.

## 7. Check the full render

```bash
cutroom check DIR/edit.json
```

It checks the loudness and the true peak, black frames, frozen camera shots (a camera aimed at an empty spot), shots where the picture camera lost the speaker, overlapping overlays and titles over slides. It writes `DIR/out/overlays-sheet.jpg` with every title and graphic. Read the sheet. Fix, render again (only the changes are redone) and check again before handing over.

## The vertical version and clips

- `cutroom render DIR/edit-9x16.json [--preview A-B]` draws the finished edit again at 1080x1920 with the same cuts and sound; `cutroom stills DIR/edit-9x16.json 12,40` draws stills of it (`references/longform.md`, The vertical version).
- For clips of the same talk, follow `workflows/cut.md` with the rendered `DIR/out/<id>-full.mp4` as the source: transcribing the finished edit takes minutes, gives clean word times and its sound is already cleaned and levelled.

## Rules

- **Smooth beats complete.** Cut only where the join plays naturally. Under `lecture` no piece runs under 1.2 s: a lone "But" cut away from its breath sounds broken. In the edit `cutroom plan` prints, read every piece whose length (its third column) is under a second and fix each: drop an orphaned connective together with the stumble beside it, or keep a tiny self-correction ("kind of the, why") rather than jumping over it.
- Never cut a qualifier, a number or a negation to save time. Never leave a reference to removed material ("as you saw in the demo"): cut or fix the reference.
- Audience questions stay when they are good and audible. Their sound comes from the room microphone, let in only while they speak.
- Private people are not named on screen. A host's introduction of themselves is proposed as a cut.
- Subtitles stay on for the whole video. Over the screen recording they sit on a soft box so a slide's footer stays readable.
- A far, static camera: set `framing` or `fixedCrops`, check that the tracker is on the speaker against a frame and use `clips` for crisp custom graphics (`references/longform.md`).
- One spent moment a chapter at most (a title behind the speaker, a graphic). The talk is the content.
