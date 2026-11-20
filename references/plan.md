# plan.json

One file for each video: a clip or a made video is `DIR/clips/ID/plan.json`, a full edit is `DIR/edit.json`. The session writes it, `cutroom plan` checks it and resolves its edit, `cutroom render` draws it. Everything that can change is in it, so a re-cut is an edit to this file.

**A plan is checked before anything runs.** Every verb that reads a plan reads it against the schema in `cutroom/plan.py`. A field the schema does not know stops the verb with exit code 2 and the nearest known name: "`captons` is not a field of a plan; did you mean `captions`". A misspelt prop of a kit component stops it the same way.

**The profile fills what the plan leaves out.** `"profile"` names who watches (`references/audiences.md`). Its rows fill the plan's cut points and look, its `captions` and its `layer`. Every step reads its own rows from the same table. A value written in the plan wins over the profile's. A plan that names no profile is read under `calm`.

## Time references

Anything that happens at a moment (`from`, `to`, `at`, `until`, a zoom's `t`) takes a reference in place of a number whenever it is tied to speech or to the music:

| form | meaning |
|---|---|
| `"#5096"` | the start of word 5096 |
| `"#5096.e"` | the end of word 5096 |
| `"#5096+0.3"`, `"#5096-0.2"` | with an offset in seconds |
| `"#5096@2"`, `"#5096@last"` | the second or the last time that word plays (a cold open repeats material) |
| `"b16"`, `"b16+0.1"` | the sixteenth beat of the plan's music as its bed is laid (`"b1"` is the first) |
| `12.5` | 12.5 s of the finished video (edit time) |
| `"end"`, `"end-2"` | the video's end, less seconds |

A word is one of the recording's transcript, or of the narration's `voice.words.json` where the plan's `spine` is `voice`. A reference to a word or a beat the edit cut is an error, never a silent drift. Write a bare number only for the few things tied to neither.

## Schema

```jsonc
{
  "id": "01-leaders",                       // the folder's name; output files use it
  "title": "Seven AI leaders, one uncomfortable pattern",
  "job": "cut",                             // cut | edit | make
  "profile": "talk",                        // from brief.json; a value written in the plan wins over the profile's
  "placements": ["linkedin", "shorts"],     // where it is posted (references/audiences.md)
  "spine": "source",                        // source: recorded speech | voice: the narration `cutroom voice` speaks | music: a track's beats
  "source": {
    "video": "/abs/path/CAMERA_A.MOV",        // the picture: the best camera original
    "audio": {"path": "/abs/zoom-recording.mp4", "stream": 0,     // the microphone, from project.json
              "offset": -76.28, "drift": -1.4e-5, "ref": 1746.9,   // audio time = picture time + offset + drift * (t - ref)
              "snr": 31.4},                                        // dB: the signal-to-noise by which ingest chose it
    "words": "/abs/DIR/transcript.words.json" // the transcript the word indices refer to
  },
  "formats": ["9x16", "16x9"],               // 9x16, 16x9, 1x1, 4x5
  "palette": "paper",                        // paper | slate | editorial | nightlab | mono

  // ---- the edit: word ranges in playing order
  "edit": [
    {"words": [5764, 5782], "note": "cold open"},
    {"words": [5072, 5098]},
    {"words": [5275, 5321], "keepPauses": true},   // keep the pause before a punchline
    {"words": [5520, 5544], "maxPause": 1.2, "tail": 0.6},  // tail: seconds it rings out after its last word (a laugh)
    {"words": [5610, 5611], "inAt": "#5610-1.5", "outAt": "#5611.e+2"}   // cut by time (A part cut by time, below)
  ],
  "cut": [5773, 5781],                       // words taken out of the sound (a filler, a stumble)
  "holds": {"5290": 0.8},                    // the pause after this word may run this long
  "segments": [ ],                           // written by `cutroom plan`: [{a, b, w: [first, last]}]; a piece of a take adds file and in

  // ---- the line on the first frame (references/titles.md)
  "layer": {"text": "Seven AI leaders,\none uncomfortable pattern", "hold": 3, "disclosure": "Paid partnership"},

  // ---- captions (references/captions.md)
  "captions": {
    "preset": "lecture",                     // a preset, or a Hydra caption id such as caption:word-key
    "opening": "verdict",                    // the preset of the pages that start inside the opening; null for none
    "band": true, "minPx": 64,               // the profile's band and smallest size, set again
    "fixes": {"5241": "Amodei.", "5199": "self-driving", "5200": ""},  // index -> text ("" hides it)
    "drop": [5452],                          // hidden from the captions only; the sound keeps it
    "emph": {"5096": "accent", "5311": "serif"},   // at most one a page
    "breaks": [5140],                        // a page break after this word
    "speakers": {"6012": "B", "6040": "A"},  // ledger: the speaker changes at these words
    "zones": {"9x16": [{"from": "#5301", "to": "#5313.e", "hide": true}]},  // hide, move (y) or dim over a span
    "off": false
  },

  // ---- camera (all optional; references/joins.md)
  "camera": {
    "faceFrac": 0.17,                        // the face's width over the crop's
    "eyeLine": 0.36,                         // the eyes this share of the height from the top
    "deadZone": 0.18,                        // half the hold zone's width, a share of the crop's
    "cutZoom": [1.0, 1.12],                  // calm: the framing alternates at each cut; [] turns it off
    "hint": "1250,620",                      // follow the face nearest this pixel of the source (several people)
    "zooms": [
      {"t": "#5135", "z": 1.15, "kind": "punch"},                  // at once, until the next cut
      {"t": "#5762@2", "z": 1.08, "kind": "push", "dur": 4},       // an eased push
      {"t": "#5400", "until": "#5420", "z": 1.1, "kind": "push", "release": "ease"}
    ]                                        // the pace rule writes its own with "auto": true and rewrites them on every run
  },

  // ---- layout by format
  "layout": {
    "9x16": {"use": "speaker",               // speaker | split | strip for the whole clip; the profile chooses where none is written
             "faceOn": "top",                // split: the part the streamer's face box takes, top or bottom
             "spans": [
      {"from": 0, "to": "#5072", "mode": "speaker"},
      {"from": "#5072", "to": "#5801", "mode": "stage", "visual": {"kind": "graphic", "graphic": "StanceBoard", "props": { }}},
      {"from": "#5801", "to": "end", "mode": "speaker"}
    ]},
    "16x9": {"spans": [ ], "mode": "follow", "faceFrac": 0.06}   // the plate's camera in this format: follow | full | static
  },

  // ---- what goes over it
  "overlays": [
    {"type": "NameTag", "from": 2.3, "to": "#5072-0.3", "props": {"name": "Alex Rivera", "role": "guest lecture"}},
    {"type": "Takeover", "from": "#5301-0.2", "to": "#5313.e+0.3", "props": {"words": [{"text": "Imagine", "at": "#5301"}], "size": {"v": 104, "h": 96}}},
    {"type": "QuoteCard", "from": "#6100", "to": "#6130.e", "props": {"lines": ["..."], "who": "Charles Baudelaire, 1859"}, "formats": ["9x16"]}
  ],
  "broll": [                                 // cutaways, placed once and drawn in every format (references/broll.md)
    {"at": "#5120", "for": 2.8, "shows": "a welder at work, sparks, close", "also": ["welding sparks", "metal worker welding"],
     "src": "stock/nasa-....mp4", "in": 4.0, "slot": "s3"}
  ],
  "components": {"Glass": "components/Glass.tsx"},   // a graphic of the project's own, named by an overlay's type or a cutaway's graphic
  "end": {"text": "From the full talk", "handle": "@yourhandle", "from": "end-2"},
  "progress": false,
  "grain": 0.06,

  // ---- sound (references/joins.md, references/music.md)
  "audio": {"clean": "auto", "lufs": -14},   // clean: auto | light | strong | rnn | off; lufs: the target, the profile's where none
  "sfx": [{"at": "#5091", "file": "tick", "gain": -24}],
  "music": {"file": "music/bed.wav", "beats": "music/bed.beats.json", "licence": "own"},  // own | made; gainDb and duckDb under calm

  // ---- a narration (make; references/voice.md)
  "voice": {"script": [{"id": "l1", "text": "..."}], "names": { }, "narrator": {"id": "...", "name": "...", "chosen": "2026-11-19"}},

  // ---- what goes out
  "titles": { },                             // written by `cutroom titles --keep`: title, family, cover, kept (references/titles.md)
  "tree": {"root": "03-river", "parent": "03-river", "slot": "layer", "path": [ ]},  // written by `cutroom variants`
  "cover": 1.0,                              // edit seconds of the cover still, where the plan chooses it
  "post": {"x": "...", "linkedin": "...", "tiktok": "...", "shorts_title": "...", "youtube_title": "..."},  // per-platform copy where no titles are kept
  "flags": ["commentary on named public figures"],
  "overrides": {"16x9": {"captions": {"preset": "lecture"}}}   // any field set again for one format
}
```

Fields the code writes: `segments` and the pace rule's zooms (`cutroom plan`), `voice.synthetic` (`cutroom voice`), `titles` and the layer's text (`cutroom titles --keep`), `tree` (`cutroom variants`). `hook` is read as the layer's other name.

## A part cut by time

`cutroom plan` finds a part's cut points from its words: its start in the quiet before its first word, its end in the quiet after its last. Three fields of a part cut it by time instead, for sound that has no words of its own:

- **`tail`:** seconds after the part's last word. The part ends exactly there, in place of the search after that word and, on the edit's last part, of the profile's `ending` row. It stops 0.04 s before the transcript's next word starts, so it never plays a word the part does not name.
- **`inAt`:** where the part starts, as a word's start or end with seconds added or taken away (`"#2280-2.5"`, `"#2279.e+0.3"`). It is a time of the recording, so it takes no `@`. The part starts exactly there, in place of the start found before its first word: inside a word, or before the first word by any length.
- **`outAt`:** where the part ends, written the same way, in place of its end after the last word. It wins over `tail`. It may sit inside a word or after the last word by any length, past words the part does not name.

The pause rule splits a part only between its own words, so the stretch an `inAt` adds before the first word, or an `outAt` or a `tail` adds after the last, plays whole. Where a part's pauses split it into pieces, `inAt` starts the first piece and `outAt` ends the last. In a plan cut from takes neither leaves the part's take. The captions show the part's `words` alone: a word heard in the added stretch that the part does not name has no caption. A word the part names that its times leave out does not play either: it has no caption and the reports do not count it. The transcript sometimes stretches one word across a scream. Its caption then stays up through the scream; `captions.fixes` hides it (`"2586": ""`).

A reaction with no words (a scream in a pause, the laughter after it) is cut this way:

- **A cold open on it,** as `stream` opens: the part names the word nearest the reaction. With the first word after it, `inAt` starts the part as many seconds before that word as the reaction needs (`{"words": [2280, 2282], "inAt": "#2280-2.5"}`). With the last word before it, `outAt` ends the part after the reaction (`{"words": [2276, 2279], "outAt": "#2279.e+2"}`). A reaction the transcript has put inside one long word is cut inside that word (`{"words": [2586, 2586], "inAt": "#2586+0.27", "outAt": "#2586+6.1"}`).
- **A clip that runs on past its last word:** its last part's `tail` where the transcript's next word starts after the tail would end, else its `outAt`.
- **A reaction in a pause between two of a part's words:** it plays where the pause is kept. `"keepPauses": true` keeps every pause of the part and `holds` lets the pause after one word run as long as it says. Without them the pause rule may cut it.

A clip that opens on a wordless reaction starts before its first word, so the opening report's first-word line warns where the reaction runs longer than that line allows. The handover says the reaction is the opening.

## Layout modes

- `speaker`: the camera plate fills the frame.
- `stage`: a visual shares the frame with the speaker. On 9:16 the panel is on top (`panelH` 820 for graphics, 608 for 16:9 images and slides), the speaker below with the face at 30 percent of the height left, the captions in the bottom band. On 16:9 the panel is on the left (1000x900) and a second camera draws a speaker-only shot for the right third (820x1080) from the original.
- `visual`: the visual fills the frame and the voice runs on (a full-screen slide, a takeover of the frame).
- `split` (`layout.<format>.use`): two crops of one recording stacked, the streamer's face box on one part and the game on the other, the captions on the seam. The face box is found once for a recording and kept in `project.json`. 9:16 only. `layout.<format>.gameIn` holds the rectangle of the recording the game part is taken from, [x, y, w, h] in the recording's pixels, the whole recording where the plan writes none: it is how a session keeps a stream's chat, alerts or overlays out of the game part. `cutroom plan` stops on a rectangle outside the recording or one that leaves the game part no room clear of the face box.
- `strip`: the whole wide picture in the middle of the frame under a strip that holds the layer for the whole clip, the captions under the picture. Nothing is enlarged, so it suits a source whose face is small and a talk whose slide matters. 9:16 only.

Under `talk` a format with no `use` takes `strip` where the speaker's crop would be enlarged more than twice, else `speaker`. Under `stream` it takes `split`.

Visuals: `{"kind": "graphic", "graphic": "StanceBoard", "props": {...}}`, `{"kind": "slide", "src": "assets/slide-57.png", "highlight": {"x": .1, "y": .6, "w": .5, "h": .08, "at": "#5137"}}`, `{"kind": "image", "src": ..., "kenburns": {"from": [1.02, 50, 50], "to": [1.1, 50, 45]}}`, `{"kind": "video", "src": ..., "trimBefore": 2.0}`. Spans side by side with the same mode continue without a transition. A change of mode animates in over 14 frames and out over 12.

## Cutaways

Under a profile a picture laid over the voice is an entry of `broll`, placed once for every format, never a span. `references/broll.md` gives its fields, its rules and its numbers. Under `calm` the list is not drawn and a cutaway is a `visual` span.

## A plan cut from takes

Takes that share no event (`workflows/cut.md`, step 2) stand in the source in place of `video`, as `project.json` lists them, with the transcript `cutroom words DIR` writes across them:

```jsonc
"source": {
  "takes": [{"path": "/abs/cap.mp4", "at": 0.0, "duration": 5.1},      // each take holds the clock from `at` for `duration` s
            {"path": "/abs/dance.mp4", "at": 5.1, "duration": 5.05}],
  "words": "transcript.words.json"                                      // the takes' words end to end, each naming its `file`
}
```

The edit is word ranges of that transcript, written as a clip's from one recording, so an ad cut from six takes is one plan. A part stays inside one take. A part whose words run from the end of one take into the next stops `cutroom plan` with exit code 2, which names the two takes, the words at the seam and the two parts to write in its place; the join between two takes is then a cut like any other. `cutroom plan` writes each piece of `segments` with two more fields: `file` is the take it comes from and `in` the second of that file it starts on. A piece runs for its length, `b` less `a`. Each piece's picture, face track and sound come from its own file.

## A plan with no camera: the make job

A plan whose `spine` is `voice` or `music` has no camera and no `source`. Its picture is its cutaways back to back and its graphics on the palette's ground.

- **`"spine": "voice"`.** The words are the narration's `voice.words.json`, which `cutroom voice` writes beside the plan. `edit` is word ranges of it and every time is a word, so a second voice times the plan again as written. Under `story` the cutaways run wall to wall: an entry with no `for` runs to the next one's start and the last to the end. The clip's own voice is written as `voice.edit.wav`, since `voice.wav` beside the plan is the narration.
- **`"spine": "music"`.** The clock is the track's beats (`music.file`, `music.beats`, `music.licence`). `edit` is one part, `{"beats": [1, 33]}`: the track from its first beat to its thirty-third, where the video ends. Every cutaway starts on a beat anchor with no offset. The video ends on a bar line or on the track's peak.
- `cutroom plan` checks the length against the profile's band, the caption pages (one to three words where the profile's are word pages; `captions.breaks` splits one), the narration's silences and a track's ending.

```jsonc
{"id": "story", "job": "make", "profile": "story", "spine": "voice", "voice": {"script": [ ], "narrator": { }},
 "edit": [{"words": [0, 87], "keepPauses": true}], "layer": {"text": "The camera freed painting"},
 "broll": [{"at": "#1-0.4", "src": "stock/openverse-....jpg", "shows": "a Paris street in 1859", "slot": "s1"},
           {"at": "#6", "graphic": "Slam", "props": {"text": "1859", "at": "#6"}, "shows": "the year 1859", "slot": "s2"}],
 "components": {"Glass": "components/Glass.tsx"}}
```

## A full edit's plan

A full edit uses the same names as a clip (`overlays`, `music`) with the fields only an edit needs beside them: `chapters`, `angles`, `audience`, `approvedCuts`, `clips`, `framing`, `fixedCrops`, `screenCrop`, `screenHold`, `shotLength`, `minShot`, `angleCycle`, `noPunch`, `premiere`, `vertical`, `source.cameras` and `captions.top`, `captions.oneLine` and `captions.burn`. `references/longform.md` gives each. A full edit's plan that writes `inserts` for `overlays` or `bed` for `music` is read with the shared names and one line says so.

## The effects budget

The profile's `effects` row caps the plan's `sfx`: two in a `stream` clip, two a minute in a `talk`, a few a minute in an `ad`, one a chapter in a `lecture`. `cutroom plan` warns where a plan passes it (`references/music.md`).

## Overlay types

`HookBar`, `NameTag`, `KeywordChip`, `QuoteCard`, `Takeover`, `Footnote`, `NumberCallout`, `ChapterCard`, `TextBehind` (props in `references/graphics.md`). Every overlay may carry `"formats": [...]` to appear in some formats only. Graphics used as a stage or a visual: `StanceBoard`, `SwapQuote`.

The kit's components, as an overlay's `type` over the whole frame or as a cutaway's `graphic` in its box, their props checked by `cutroom plan`: `Slam`, `ShoutWord`, `Burst`, `Board`, `RouteMap`, `Shot`, `Scrim`.

## Worked example

`examples/01-leaders.plan.json` is the full plan of a 2:45 clip from a lecture: a cold open on the payoff, seven people introduced on a stance board with a reveal, one takeover line, quiet ticks as chips land and a loop ending. Read it once before writing a plan with graphics.
