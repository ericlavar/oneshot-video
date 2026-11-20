# The cut job

Short clips that stand alone, cut out of one long recording: a lecture, a talk, a podcast, an interview, a stream. The standard to beat is Opus Clip, whose testers throw away 13 to 40 percent of its clips for the same three reasons every time: a cut in the middle of a thought, a clip that needs context it does not carry and a camera that loses the speaker. So the order of care is: choosing the moment, cutting it cleanly, framing the person, then decoration.

`DIR` is the job's folder, which holds `brief.json` from `cutroom brief` (`SKILL.md`). Each clip gets a folder of its own, `DIR/clips/ID/`, with its `plan.json`. Every command is a verb of `cutroom`; `cutroom VERB --help` gives its arguments.

## 1. What to make

The brief answers who watches and where. Ask a person at the Mac only what the request and the brief leave open, in one AskUserQuestion call with the recommended option first:

- **What to make:** the best 3 to 6 clips, picked by the session (recommended); moments the person names; one long segment of 5 to 20 minutes.
- **Extras:** graphics built from what was said (on by default), stock B-roll where the words are literal (the profile's share), effects within the profile's budget.

A session on a lane asks nobody: it takes the recommended answers and says in its handover what it chose. A topic the person names ("the part where I compare the CEOs") is a clip that must be made; the rest are found around it.

## 2. Ingest and transcribe

```bash
cutroom ingest SOURCE [SOURCE2 ...] --project DIR [--slides deck.pdf] [--youtube URL]
cutroom words AUDIO --stream K --offset OFFSET --out DIR/transcript \
    --context "A conference talk on AI agents. It mentions Sam Altman, Anthropic and OpenAI." [--fix "Entropic=Anthropic"]
```

- `cutroom ingest` looks at every file once (rotation, variable frame rate, HDR, size) and chooses the picture and the sound apart. The picture is the camera original with the largest face at the highest resolution: a 4K original makes 9:16 crops sharp and a 1080p edit makes them soft. The sound is the stream with the best signal-to-noise of every file synced to it: a lavalier often lands in a laptop's Zoom recording or on a second phone. It measures offset and drift, flags edited files (their offset jumps: use the originals) and marks screen recordings. Hand it everything recorded at the event and look for siblings when the person hands over one file: the same folder, `~/Movies`, `~/Downloads`, an editor's project, a file made within the hour. It writes `DIR/project.json`; copy its `audio` into each plan's `source.audio`. If the person hands over an edited 1080p file while the originals sit nearby, ask which to use and say what the crop will cost in sharpness. `--youtube URL` fetches the published video's replay graph for the marks.
- `cutroom words` takes AUDIO, `--stream` and `--offset` from `project.json`'s `audio`, so the words land in the picture's time. `--context` is one or two plain sentences with the names and terms that will be said: Whisper spells what it is told to expect. Whisper finds the language from the recording; `--lang hr` sets it.
- It writes two files. `DIR/transcript.words.json` holds every word with its times and `?` on doubtful words. `DIR/transcript.transcript.txt` holds a sentence a line: `[0:36:29.1 #5088] CEO of OpenAI, Sam Altman, ...`. The `#index` is how every later step names a word. Never write a time by hand: always word indices.
- It runs about 12 times faster than the recording: an hour in about five minutes.
- **Takes.** Files that share no event, such as an ad's lines said one after another, are takes. `cutroom ingest TAKE1 TAKE2 TAKE3 --project DIR --takes` lays them end to end on one clock in the order given and lists them in `project.json` under `takes`, each with its `path`, the second of the clock it starts at (`at`) and its `duration`. Say which they are, since the alignment cannot tell takes from a short event: without `--takes` ingest aligns every file to one picture as one event. The takes of one project share one picture size. Then `cutroom words DIR --out DIR/transcript` transcribes each take once with the language heard in it and lays their words end to end, so `#index` runs across the whole project and each word names its `file`. A plan names the takes in its `source` (`references/plan.md`, A plan cut from takes). A part stays inside one take: a part whose words run from the end of one take into the next stops `cutroom plan`, which names the two parts to write in its place.

## 3. The marks

```bash
cutroom marks DIR [--clips clips.txt] [--chat chat.txt]
```

It writes `DIR/marks.json` and `DIR/transcript.marked.txt`, the transcript with each mark beside the sentence it falls in: the replay graph's peaks, the loud seconds, the room reacting where a room microphone exists, a stream's own clips, a burst of chat. Under `stream` the marks come first. Read `references/selection.md`, The marks.

## 4. Find the clips

Read `references/selection.md` before the first selection of a session. The profile's length and opening are in `references/audiences.md`. Read `references/attention.md` for the hook families, which every candidate under a profile names in its `hookFamily`.

1. Read the whole transcript (the marked one where it exists). Map the talk: sections, claims, stories, jokes, lists, the lines that would survive being quoted alone.
2. Draft 12 to 25 candidates in `DIR/candidates.json` (the schema is in `references/selection.md`): word ranges, a working title, the first three seconds, the payoff, why it stands alone, its format and preset, a sentence on each axis. Under a profile each also carries its `opening`, its `layer` and its `hookFamily`. Rank them against each other; absolute scores predict little.
3. Gate them:

   ```bash
   cutroom find DIR/candidates.json [--min 30 --max 75]
   ```

   It resolves every range to real cut points and prints each candidate's exact first and last sentence, its length and its warnings: an opening on "so", "and" or "but", an ending in the middle of a sentence, a reference such as "this" or "he" with nothing before it, a length outside the brief's, doubtful words and, under a profile, `OPEN-SLOW`, `OPEN-FLAT`, `NO-LAYER`, `FIRST-FRAME` and `OPENING`. It writes what it found into each candidate as `_resolved` and the same list as `DIR/candidates.md`, and ends with 4 where any candidate warns. Fix or drop what fails. A candidate that needs the minute before it gets that context moved in or is dropped.
4. Present the picks with AskUserQuestion (multiSelect, up to four a question): the label is the title and length, the description the opening line and why it works, the recommended ones first. A session on a lane takes the top 3 to 5.

## 5. Plan each clip

Write `DIR/clips/ID/plan.json` with `"job": "cut"`, the brief's `profile` and `placements`, the `source` from `project.json` (`video`, `audio`, `words`), its `formats`, its `edit` and its `layer`. Read `references/plan.md` for the schema, `references/joins.md` for cuts, the camera and sound at a join, `references/captions.md` for presets, `references/graphics.md` for overlays and the stage layout.

1. **The edit.** Word ranges in playing order. Tighten: cut tangents, restarts and filler (`"cut": [indices]`), keep the pauses that carry a joke (`"keepPauses": true`). Under a profile the candidate's `opening` is the first part. A cold open puts the payoff line first (3 to 8 s), then the setup; the full line plays again in the passage. Under `stream` the cold open is the reaction, which often has no words (a scream in a pause, the laughter after it): its part names the nearest word and is cut by time with `inAt`, `outAt` or `tail` (`references/plan.md`, A part cut by time).
2. **Proofread the captions.** Read every line of the resolved edit (step 6 prints it). Fix misheard words by index in `captions.fixes` (names, numbers, "not"). The words marked `?` are where the two transcribers disagree: check them against the context.
3. **Format and layout.** Choose for each clip: 9:16 when the person is the content, 16:9 when the slide or the room is, both when unsure. The profile chooses the layout where the plan names none: `split` for a stream (the face above the game), `strip` for a talk whose speaker crop would be enlarged more than twice, else `speaker`. A lecture clip with slides takes the stage layout, so graphics never cover a face.
4. **Visuals.** The speaker's own slides first (crisp, from the deck), their photos, frames from the talk. Then graphics built from what was said: a stance board for "who believes what", a takeover for the one line that matters, a quote card for a quote, a counter for a number. Stock only where the words are literal (step 7). Nothing on screen may say what the speaker did not say.
5. **Style.** For a person at the Mac, one AskUserQuestion per clip with the recommended preset first and the alternatives, using a short text mock of the frame as its preview. A session on a lane takes the recommendations.
6. **Sound.** The voice and the room's own tone; `stream` keeps the stream's own sound. Effects only on graphic events, within the profile's budget (`references/music.md`). No bed under `talk` or `stream`.

## 6. Resolve the edit

```bash
cutroom plan DIR/clips/ID/plan.json
```

It checks the plan against the schema, resolves the word ranges to cut points under the profile's pauses, runs the pace rule (its punch-ins marked `"auto": true`), checks the cutaways and the effects budget, writes `segments` into the plan and prints the edit as text. It ends with 4 where a check warns: read each warning. Read the edit line by line: every head starts a thought, every tail finishes one, nothing important was cut and no range sweeps in a stumble or an aside ("Oh. Anyways. One hour of sleep." hides inside ranges that look clean in the transcript). Run it again after every change to the edit.

## 7. B-roll

Under a profile whose `B-roll` row asks for it, `cutroom plan DIR/clips/ID/plan.json --slots` lists the joins and still stretches a cutaway may cover, each with its sentence. It reads the joins from the camera file of the clip's first format (`plate-9x16.camera.json` beside the plan of a 9:16 clip), which `cutroom stills` writes, so draw one still first (`cutroom stills DIR/clips/ID/plan.json 0`) and again after the edit changes; without the file it lists the still stretches alone. Mark the slots, search, look and fetch as `references/broll.md` says (`cutroom stock search`, `sheet`, `frames`, `get`), write the `broll` entries and run `cutroom plan` again. A Pexels, Pixabay or Coverr search runs with the prefix `cutroom keys DIR` prints.

## 8. Titles and the layer

Write `DIR/clips/ID/titles.json`, about twelve lines in six families with the word range each `pays`. `cutroom titles DIR/clips/ID --real real-titles.txt` checks them and writes the reader's folder. A fresh session reads `titles.read/` as the viewer and names its picks. `cutroom titles DIR/clips/ID --keep 7,2,11` keeps three and writes the layer's text. Read `references/titles.md`.

## 9. Stills and the critic

```bash
cutroom stills DIR/clips/ID/plan.json 0,2,10,30
```

Look at every still: the face clear of captions and graphics, nothing in the platform's zone, text readable at a phone's size, the layer on frame 0, no collisions. Then spawn a fresh-eyes critic (an agent with no other context) with only the stills, the edit as text, the plan and `references/review.md`. It lists the defects. Fix them, then render.

## 10. Render

```bash
df -h /System/Volumes/Data             # a render needs about 5 GB free
cutroom render DIR/clips/ID/plan.json --formats 9x16 --concurrency 3
```

It makes the voice, tracks the face, crops the camera plates from the original, times the captions again on the finished voice, renders with Remotion (hardware H.264, muted) and mixes and masters the sound to the profile's loudness. A 90-second clip takes about 3 to 6 minutes a format. Run long renders in the background and go on with the next clip. Headless Chrome times out when the Mac is saturated (Spotlight indexing, cloud sync, swap near full: check `uptime` and `sysctl vm.swapusage`); the render tries once more at half concurrency and `--concurrency 2` avoids it on a busy Mac. Each render keeps what did not change, so a re-render costs only what the change touched.

## 11. Check

```bash
cutroom check DIR/clips/ID --format 9x16
```

It probes the file, runs the opening report and the cut report under the profile and writes the middle frame of each cutaway. Read `references/review.md` for every line and its number. Fix what fails (exit code 1) and what warns (exit code 4), or say in the handover why a warning stands. Give the cutaways' sheet to a fresh session to name what each shows.

## 12. Variants

```bash
cutroom variants DIR/clips/ID --kept --opener in-order --hold all
```

Each option writes one child that differs from its parent in that slot alone: `--opener` (in order, or a cold open on other words), `--layer`, `--hold`, `--length` (parts left out), `--caption`, `--layout`, `--title` and `--kept` for the two kept titles after the first. Children sit beside their parent and render only what their slot changed. A campaign's clip that is climbing gets a new first frame for the next campaign this way.

## 13. Package and hand over

```bash
cutroom package DIR [--clips 01,03]
```

It writes `DIR/exports/<date>/ID/`: one file for each format (`slug.9x16.mp4`, `slug.16x9.mp4`), the cover, `captions.srt`, `credits.txt` (every fetched file the clip uses and the licences of third-party images), `post.md` (each placement's post from the kept titles, the credits a licence asks for and where Hydra's rules for the post are) and `row.json` (the clip's row: its profile, opener, layer, layout, title family and the fields its results come back into). It also writes `DIR/exports/<date>/index.html`, a review page with every clip side by side: open it for the person.

The handover: the clips with their lengths and one line on why each works, the export folder, anything flagged (claims about named people are commentary; numbers and quotes to check; licences) and the obvious next steps (a shorter cut, another layer, the 1:1 version). Never publish: the person posts.

## Re-cuts

Edit the plan, never the output. "Tighter" changes `edit` or adds `cut` words; "other captions" changes `captions.preset`; "move the graphic" changes its `from` and `to`. Run `cutroom plan` when the edit changed, then `cutroom render`: it rebuilds only what the change touched. A change to the sound alone takes `cutroom render PLAN --audio-only`.

## Rules that came from getting it wrong

- Word indices, never timestamps. Whisper's own word times run 100 to 300 ms late and Parakeet's long pass sometimes drops a stretch, so the two are merged, `cutroom plan` checks the sound before cutting a pause and `cutroom render` times the captions again on the finished voice.
- A cold open repeats words, so a reference to a repeated word needs `@2` or `@last` (`"#5765@2"`).
- The picture comes from the best original, cropped once. A punch-in is a crop of the source, never a zoom of the plate.
- Never crop a slide to fit 9:16. Use the stage layout, `strip` or the deck page.
- Captions: mixed case, one accent word a page at most, no emojis, nothing over the face, nothing in the platform's zone.
- One spent moment a clip (a takeover, a reveal or a word behind the speaker). Everything else stays calm so that moment lands.
- Claims about named public figures are commentary: say so in the handover. Private people are never named on screen.
- Do not fetch or run code from strangers' repositories while working. The tool's own folder holds the toolchain it was tested with.
