# Joins: how cuts, moves and sound meet

A join is a place where two pieces of sound or picture meet: every cut of an edit, every cutaway coming in and going, every move of the camera. A viewer notices a join when the sound stops at it, when the picture that comes in is still or when the framing hardly changes. The two rules the research supports best are that the sound runs unbroken across every cut and that the shot coming in is already moving: viewers missed a quarter of the cuts between two views of one scene and a third of those that fell on a sudden start of motion (Smith and Henderson, 2008). The effect mostly vanished with the sound taken away (Smith and Martin-Portugues Santacreu, 2017).

Under every profile but `calm` the rules below are code: `cutroom plan` and `cutroom render` hold them and the cut report of `cutroom check` measures each one (`references/review.md`). Under `calm` cutroom's own mix and camera hold, listed at the end. "Craft" marks a rule that editors agree on and nobody has measured.

## Cuts

- **Cut on words, land in silence.** `cutroom plan` puts each part's head a little before its first word and its tail a little after its last, at the quietest point in reach. It refuses to cut a pause that is not quiet. Never write a time by hand: an edit is word ranges (`references/plan.md`).
- **Cuts fall where a thought ends,** on a sentence or a clause wherever the edit allows. Viewers blink together at the breaks in a story (Nakano and others, 2009).
- **Hard cuts are the default.** One transition a clip at most, each with a reason (below). A crossfade between two parts of the same speech reads as a mistake. A change of framing reads as an edit.
- **Pauses.** The profile cuts pauses longer than its budget (table below). Keep the pause before a punchline, after a dry line and in reflective material with `"keepPauses": true` on that part, or a `holds` entry on one word. A clip with every breath removed sounds like a machine.
- **Filler inside a sentence: hide it, do not cut it.** Cutting every "like" leaves pieces of half a second and a jump cut each second. Put the word in `captions.drop` (hidden, still heard) and keep the take whole. Cut from the sound only fillers that sit at a clause's edge or in a stumble.
- **No piece is too short to read.** Under a profile a run of words shorter than the shortest piece, split off only by a pause, joins its neighbour with the pause. For the rest, drop an orphaned connective with the stumble beside it, or keep a tiny self-correction rather than cutting around it.
- **A removed word leaves no trace.** Check every join that removes words by reading the render back: the cut report transcribes two seconds around each join and lists the planned words it does not hear.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| No piece shorter than | 1.2 s | cutroom's `minRun`, from full edits | `CUT_REPORT.shortest` |
| `talk`: a pause is cut in the opening when longer than | 0.45 s | `DESIGN.md` 4.2 item 2 | `talk.pauses.first8` |
| `talk`: after the opening | 0.7 s | `DESIGN.md` 4.2 item 2 | `talk.pauses.after` |
| `stream`: in the opening | 0.35 s | a starting value | `stream.pauses.first8` |
| `stream`: after the opening | 0.5 s | a starting value | `stream.pauses.after` |
| `ad`: throughout | 0.35 s | the ads Hydra measured | `ad.pauses.after` |
| `lecture` and `calm`: throughout | 0.7 s | cutroom's own cut points | `calm.pauses.after` |
| A part starts before its first word, about | 0.1 s | cutroom's own cut points | `calm.cutPoints.lead` |
| A part ends after its last word, about | 0.22 s | cutroom's own cut points | `calm.cutPoints.tail` |

## Sound

- **Sound never stops at a cut.** Under every join runs the room's tone: the recording's own quietest second, looped and laid at the floor measured each side of the join wherever the voice falls under it.
- **Two pieces of voice overlap.** A crossfade centred on the quiet point, at even power where the pieces are unrelated and even gain where they hold the same sound. The incoming piece moves a few milliseconds so a steady sound running through both (the room's hum) meets itself in phase.
- **The voice keeps its level** each side of a join. Where it would jump, the fader is ridden in the pause at the join: the quieter side up, the louder down.
- **The bed gives way to the voice** through a sidechain compressor keyed by the voice's words, so the bed sits a fixed distance under speech and rises in a long gap. Listeners wanted speech at least 10 LU above music. People who do not mix for a living wanted about 4 LU more (Torcoli and others, 2019).
- **Sound and picture agree within one frame.** Drift is heard from 45 ms when the sound is early and from 125 ms when it is late (ITU-R BT.1359, read through secondary pages). The limiter makes up its own look-ahead, so the sound in the file plays on the sample the voice put it.
- **Loudness.** The master brings the file to the profile's target, holds its loudest three seconds near it and limits its true peak in the file as encoded (`references/audiences.md`). A scream in a stream is loud while the file stays unclipped.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The crossfade between two pieces of voice | 12 ms | Craft: under 5 clicks, 5 to 15 suits speech, over 100 is heard as a mix | `JOINS.crossfade` |
| The incoming piece moves to meet a steady sound, up to | 5 ms | Craft | `JOINS.align` |
| The voice holds its level across a join within | 3 dB | Craft | `JOINS.voiceKeep` |
| read over the voiced frames each side, for | 400 ms | Craft | `JOINS.voiceSpan` |
| The bed sits under the voice while words play | 12 LU | Torcoli and others, 2019 | `DUCK.underVoice` |
| The bed gives way with a time constant of | 15 ms | Craft | `DUCK.attack` |
| The bed comes back with a time constant of | 400 ms | Craft | `DUCK.release` |
| The bed rises in a gap between words longer than | 1 s | Craft | `DUCK.gap` |
| by | 5 dB | Craft; with the attack it moves at most 4.8 dB in 50 ms | `DUCK.duckDb` |
| The cut report passes the bed under speech between | 10 to 16 LU | Torcoli and others, 2019 | `CUT_REPORT.bedBelow` |
| with no change of the bed larger than | 6 dB | DESIGN-2.md 5.4 | `CUT_REPORT.bedChangeDb` |
| within | 50 ms | DESIGN-2.md 5.4 | `CUT_REPORT.bedChangeS` |
| Sound against picture, within | 1 frame | ITU-R BT.1359 | `CUT_REPORT.syncFrames` |
| The file's loudness within the target, by | 1 LU | DESIGN-2.md 5.4 | `CUT_REPORT.lufsTol` |
| The file's true peak in the report, at most | -1 dBTP | Spotify's published figure | `CUT_REPORT.truePeak` |

**A new speaker** cuts with their sound: the next speaker's voice and picture change together. A voice that leads its picture by 6 to 12 frames (craft) is not drawn by the code.

## The voice

The sound comes from the best recording at the event, which `cutroom ingest` finds by measuring every audio stream (on one lecture the lavalier in a laptop's Zoom recording beat the 4K camera's own microphone by 19 dB). The voice is cut on the edit, then cleaned by its measured signal-to-noise ratio (`"audio": {"clean": "auto"}`):

| Measured SNR | Chain | Typical source |
|---|---|---|
| 24 dB and up | light: high-pass at 80 Hz, a gentle FFT denoise, compression at 2.5:1 | a lavalier, a studio microphone |
| 14 to 24 dB | strong: more denoise, a lift at 3.2 kHz, compression at 3.5:1 | a phone near the speaker |
| under 14 dB | rnn: RNNoise at 85 percent, then strong | a phone in a hall with an audience |

The cleaned voice ends at -16 LUFS and the master brings the file to the profile's target. Force a chain with `"clean": "light"`, `"strong"`, `"rnn"` or `"off"`, or write a chain of ffmpeg filters in `audio.chain` for an unusual room. For a change to the sound alone (a better source, another chain, a bed), `cutroom render PLAN --audio-only` rebuilds the voice and the mix, lays them onto the renders that exist and says whether the burned-in captions still sit on the new voice.

## Picture

- **The incoming shot is moving.** A cutaway starts where its motion has begun (`references/broll.md`). A punch-in lands on a move of the head or hands, or on the stressed word where the speaker is still.
- **A cut inside one camera changes the framing** enough to read as a second camera, with the eyes at the same height before and after, or a cutaway covers it.
- **Moves are slow or instant.** A follow, a push or a pan across a still crosses the frame slowly. Anything faster is a cut or a whip. A camera move judders when it crosses the frame faster than its full width in seven seconds at 24 frames a second (RED's guide for its own cameras).
- **One frame rate.** The file plays at the main picture's rate. Every insert is brought to it with no repeated frame.
- **The pace rule.** Where the picture would hold still longer than the profile allows, `cutroom plan` lays a punch-in of 1.15 cropped from the source on the latest move or stressed word that keeps the stretch inside the limit. It marks each one `"auto": true`. A cutaway, a layout change or an overlay coming in counts as a change of picture. A hand-written zoom is never touched and a second run changes nothing. `stream` takes one punch-in on the face at the reaction: on the loudest second of the strongest mark of `cutroom marks` that plays in the clip (the mark's `peak`, else its start), held until the mark ends, or to the next cut where the mark runs past it or ends within the shortest piece's length.
- **A change of picture near a cut lands on it.** Under every profile but `calm` the layer's leaving and the coming and going of an overlay drawn over the whole frame (a `Takeover`, a `Shot` or a `RouteMap`) land on a cut of the edit within half a second of them, with the overlay's caption zone, since two changes a few frames apart read as a flicker.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| A cut inside one camera changes the crop's size by at least | 15 percent | Craft: the 30-degree rule and editors' punch-ins | `PICTURE.cutChange` |
| with the eyes level, within the height's | 3 percent | cutroom's own measure | `PICTURE.eyesLevel` |
| A move crosses at most, of the frame's width a second | 1/7 | RED | `PICTURE.moveMax` |
| The follow leaves the face alone, from the crop's middle, within | 12 to 30 percent | cutroom's own camera | `PICTURE.zone` |
| The follow cuts where it would hold the face at its edge longer than | 4 s | cutroom's own camera | `PICTURE.cutAfter` |
| The layer's leaving or a full-frame overlay's coming and going lands on a cut within | 0.5 s | Netflix's rule for a caption near a cut, by analogy | `CAPTION_TIMING.cut` |
| A punch-in | 1.15 | `DESIGN-2.md` section 10 item 3 | `talk.pace.punchIn` |
| `talk`: the picture changes in the opening at least every | 3 s | `DESIGN.md` 4.3 item 6 | `talk.pace.first8` |
| `talk`: after the opening, at least every | 6 s | `DESIGN.md` 4.3 item 6 | `talk.pace.after` |
| A face in the camera's medium shot on 9:16, of the crop's width | 17 percent | cutroom's own framing | `calm.opening.face` |

## The camera

The virtual operator holds a locked shot while the face stays inside its zone and, when it leaves, moves to a new framing that starts before the face reaches the edge, since it knows the future. Every crop comes from the original's own pixels, punch-ins included.

- **Framing.** On 9:16 the face takes about 17 percent of the crop's width with the eyes 36 percent from the top. On a 16:9 speaker shot it takes about 9 percent, so the room stays in frame; the stage layout's speaker shot takes 20 percent. A `strip` shows the whole picture, so nothing is enlarged.
- **Sharpness.** From a 4K original a 9:16 medium shot is enlarged about 1.6 times; from a 1080p file 3 times or more and it looks soft. The opening report warns past twice. Above that use the original, a wider framing (`camera.faceFrac` 0.12), `stage` or `strip`.
- **Pushes.** A slow push of 1.00 to 1.08 over 2 to 4 s while a thought builds (`camera.zooms`, `"kind": "push"`), then a hard cut back.
- **No simulated handheld shake,** no rotation, no spinning transitions.
- **Several people.** Give each person a span with `camera.hint` (a pixel of the source near their face) and cut on turns. Keep every shot at least 1.5 to 2 s. Ignore one-word interjections ("right", "exactly") when deciding whose turn it is. Where two faces fit one crop, frame both.
- **Wide shots leak.** A wide frame shows whatever is on the projector: numbers never said, a video-call popup, the answer to your own reveal. For 16:9 speaker spans use a follow shot (`"layout": {"16x9": {"mode": "follow", "faceFrac": 0.06}}`) unless the slide is the point. Look at the slide in every wide still.

## Slides and screens

- Never crop a slide or a screen to fit 9:16. Use the stage layout with the slide in the panel, `strip`, or a `visual` span (`references/graphics.md`).
- Use the speaker's own deck (`cutroom stock deck deck.pdf --out DIR/assets/`) in place of the filmed projection, which is washed out and keystoned. A deck page may be pushed in 1.6 to 2.2 times on the region being discussed. A filmed projection never past 1.3.
- Highlight the phrase being read (`visual.highlight`), 3 to 6 frames before it is spoken.

## Cold opens and loops

- A cold open is 3 to 8 s of the payoff, cut on words, then a hard cut to the setup with a change of framing. The layer sits over it. Under `stream` the reaction always opens the clip (`references/selection.md`).
- A loop ending ends on a line that flows into the first one. It is a slot a variant tests, never a default (`references/audiences.md`). No end card on a looping clip.

## Transitions

One a clip at most, each with a reason. A hard cut everywhere else.

| Transition | When |
|---|---|
| match cut | the same gesture, framing or word across a cut |
| whip | a change of place or of source; a cutaway enters with `"whip": "left"`, `"right"` or `"up"` |
| zoom blur | going into a slide or a screen |
| glitch | only when the content is about something breaking |

## Under `calm`

A plan that names no profile keeps cutroom's own mix and camera. Each piece of the voice fades to silence and in again at every join with nothing under it, a bed is ducked in one step while words play, the camera alternates its zoom at every cut inside one shot so a jump cut reads as a second camera and each piece's frames are rounded on their own. Captions keep each preset's own timing (`references/captions.md`).

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| Each piece fades out and in, end to end, over | 12 ms | cutroom's own mix | `calm.joins.fade` |
| A bed sits at | -22 dB | cutroom's own mix | `calm.bed.gainDb` |
| and ducks while words play by | 8 dB | cutroom's own mix | `calm.bed.duckDb` |
| A cut inside one shot alternates the zoom between | 1.0 and 1.12 | cutroom's own camera | `calm.picture.cutZoom` |
