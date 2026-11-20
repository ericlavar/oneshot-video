# Long-form edits: the edit job's files

The edit job (`workflows/edit.md`) makes a whole recorded talk into one finished video under the `lecture` profile. This page holds its files: the story pass, the graphics, the overlays, the keys of a plan for an awkward room, the breaths and the vertical version. A full edit's plan is `DIR/edit.json`, checked against the same schema as a clip's (`references/plan.md`), with the fields only an edit needs beside the shared ones.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The teaser, in lines | 3 to 4 | `DESIGN-2.md` 4.2 | `lecture.opening.teaserLines` |
| The first claim lands by | 30 s | YouTube measures an intro as the share still watching at 30 s | `lecture.opening.firstClaimBy` |
| A chapter starts every | 180 to 480 s | Guo, Kim and Rubin, 2014 | `lecture.opening.chapterEvery` |
| A speaker shot runs, cut on a sentence end, at least | 6 s | cutroom's director | `lecture.pace.fastest` |
| and at most | 14 s | cutroom's director | `lecture.pace.after` |
| A pause is cut when longer than | 0.7 s | cutroom's own cut points | `lecture.pauses.after` |
| No piece shorter than | 1.2 s | cutroom's full edits | `lecture.cutPoints.minRun` |
| A subtitle page holds at most, in characters | 84 | Netflix's two lines of 42 | `lecture.subtitles.chars` |
| Effects a chapter, at most | 1 | a starting value | `lecture.effects.perChapter` |
| The end kept clear for YouTube's end screen | 20 s | YouTube Help, answer 6388789 | `lecture.ending.clearEnd` |
| Loudness | -14 LUFS | Spotify's figure; YouTube plays near it | `lecture.loudness.lufs` |

## structure.json (the story pass)

```jsonc
{
  "talkStart": 231, "talkEnd": 14980,                  // word indices
  "chapters": [{"title": "Part I · What is AI?", "at": 402}],
  "proposedCuts": [{"id": "x01", "from": 5210, "to": 7400, "what": "Live demos", "why": "tools date quickly; two demos failed",
                    "minutes": 11.5, "recommend": true, "note": "Live demos removed for copyright reasons"}],
  "stumbles": [[812, 814]],                            // restarts inside kept material
  "teaser": [{"from": 9120, "to": 9141, "line": "..."}],
  "broll": [{"kind": "Timeline", "from": 1020, "to": 1188, "idea": "AI winters", "props": { }}],
  "fixes": {"145": "Rivera"},
  "estimatedMinutes": 64
}
```

## B-roll graphics (full frame, `visual` layout inside an overlay)

Beats are word references; the renderer turns them into times on the overlay's clock.

| graphic | props |
|---|---|
| `BigNumber` | `value, decimals?, prefix?, suffix?, label, at, title?, sub?, subAt?` |
| `Timeline` | `title?, points: [{year, label, at, level 0..1, winter?}]` (a hype curve that draws itself; winters dip) |
| `Tokens` | `title?, word, pieces[], ids[], at, idsAt?, note?` |
| `NextToken` | `title?, prompt, options: [{word, p}], at, pickAt?, temps?: [{t, at}]` (temperature reshapes the bars) |
| `Steps` | `title?, steps: [{label, sub?, at}]` |

Keep each graphic on screen 6 to 20 s, while the speaker explains exactly that; cut back to the speaker for the punchline.

## Overlays

`edit.json` `overlays`: `{kind, from, to, overlays: [...], layout: [...]}` with word references. `title` (TextBehind + NameTag over the first shot), `chapter` (ChapterCard), `note` (KeywordChip where a section was removed), `broll` (a full-frame graphic). Each is rendered by Remotion over its slice of the picture and laid over the timeline; the voice keeps running underneath.

## Timing

A 100 minute talk: transcription about 10 min, tracking 15 to 25 min, story pass by an agent about 15 min, shots about 1 to 2x realtime of the final length with four parallel hardware encodes, overlays a few minutes, final pass (subtitles, sound) about 10 min.

## Plan keys for awkward rooms

| key | what it does |
|---|---|
| `edit[].tail` | seconds the part rings out after its last word (applause, a laugh), past the 0.6 s cap |
| `fixedCrops` | `{"close.stage": [x, y, w, h]}` on the source: a framing chosen by eye for a static camera |
| `framing` | zoom per angle (`{"close.medium": 2.8}`) when face-sized crops do not fit (a far camera) |
| `clips` | `[{src, from, to, captionsOff?}]` pre-rendered video laid straight over the picture by ffmpeg, before the subtitles; a `.mov` with alpha (png or prores 4444) keys itself. For pixel art and custom title sequences that Remotion would soften |
| `captionsOff` | on an overlay or a clip: no subtitles under it (a title card that already shows the words) |
| `sfx` | `[{at, file, gain}]` in full edits too: kit names (`whoosh-soft`) or paths, at word references |
| `music` | `{file, at, gainDb}` a pre-composed music bed, or a list of them (not looped, not ducked: it carries its own dynamics) |
| `screenHold` | seconds the deck stays up after a slide change before the speaker cycle may return (default 6) |
| `captions.top` | `[[from, to], ...]` subtitles at the top of the frame over slides with text along the bottom |
| `captions.oneLine` | `[[from, to], ...]` one-line subtitles where a slide has text both top and bottom |
| `captions.burn` | `false`: no subtitles burned in; the .srt is still written beside the video. Burning them in needs ffmpeg with libass |
| `audio.chain` | an ffmpeg filter chain for the voice instead of the measured light/strong/rnn choice |
| `angles` with `#i@last` | an angle for one copy of a line the cold open plays twice (the body's copy) |
| `holds` across a cut | a hold on the last word kept before cut words gives the word after the cut that much lead-in, so a removed "Good job." leaves its pause |
| `edit[].outAt` / `inAt` | `"#i+0.145"`: end or start a part inside a word, for a repeat said in one breath; splice at the closure of the same stop consonant in both copies ("chat\|bot"), read at 5 ms first |

Check every join that removes words by reading the render back (`cutroom words` on 5 s around it): a clipped word
drops out of the transcript ("chatbot, and 0.3%" read back as "chatbot, 0.3%" was a clipped "and").
A keyword plate on a slide (top or bottom) decides which side the subtitles take: test the subtitle box against
the plate on the slide under each subtitle and use the free side (`captions.top`, `captions.oneLine`).

One camera only: wherever the director wants the room (audience, speaker out of frame) it takes the picture
camera's whole frame. An angle asked for in `angles` is never merged away for being shorter than 2.5 s.

A far camera with a small face: the face tracker may lock onto someone in the audience (a still, well-lit face
wins). Check `track-close.json` against a frame before directing; a lone speaker on a stage tracks better by
background difference (median frame of the stage band, the moving figure is the blob).

## Breaths

`cutroom voice breaths SOURCE --words DIR/transcript.words.json --out DIR/voice-debreath.wav --report DIR/breaths.json`
lowers every gap between words by 14 dB (from 120 ms after a word to 40 ms before the next), which takes
inhales, lip noise and PA hiss out while words keep their room. Gaps that hold their own sound (laughter,
an answer, applause) are left alone and listed as reactions. Point `project.json` `audio.path` at the result.

## The vertical version of a full edit

`cutroom render DIR/edit-9x16.json [--preview A-B]` renders the finished 16:9 edit again at 1080x1920 with
the same segments, shot list (`edit.shots.json`), caption timing (`tokens.json`) and sound (`mix.wav`), so the
cut points and the sync are the 16:9 edit's. The plan is a copy of `edit.json` with its own `clips` (graphics
drawn for 9:16) and a `vertical` block:

| key | what it does |
|---|---|
| `panel` | `{cam, y, h}` the screen camera (the deck) as a full-width panel; 608 px tall keeps a 16:9 slide whole |
| `zoom` | framing per 16:9 angle (`{"close.wide": 1.0, "close.stage": 1.4, "screen": 2.0}`): the speaker camera full-bleed below the panel, cropped from the original and never past 2x upscale |
| `eyeY` | where the speaker's eyes sit in the frame (output px) |
| `frame` | `[{from, to, cx?, zoom?}]` a framing chosen by eye where the tracker is wrong (a host at the podium) |
| `captions` | `{preset, palette, y}` word-timed Remotion captions (`karaoke` glides a box word to word) |
| `clips[].behind` | the clip goes under the speaker: Apple Vision's matte of the band in `behindBox` is laid back over it |

Two pieces of the same framing joined by a jump in source time get different framings, so a filler cut reads
as a camera change. A behind clip takes the close framing and ends at a jump cut that falls late in it. Shots
are cached by content; captions render in chunks (`--chunk`), each cached.
