# Music and sound effects

A bed is music or room sound that runs under the voice. In `ad` and `story` a bed follows the words. In `promo` the track is the spine and every cut is a beat. `stream`, `talk` and `lecture` burn in no music: a stream has its own sound and a speaker needs none, so under them the room's own tone runs under every join (`references/joins.md`). A `lecture` may lay music under its teaser and its title.

## Where a bed comes from

No free library of music has an API that covers a company's use. Pixabay's music is outside its API, YouTube's Audio Library has none, Jamendo's is for non-commercial use and Freesound negotiates commercial use of its API case by case. The platforms' own libraries stay inside each platform: TikTok's commercial sounds may be used only within TikTok, Meta's only on Meta's products. A label's song burned into a file brings a claim on YouTube and a mute on Meta and TikTok. So a bed that is burned in is one of three things. The plan says which in `music.licence`:

1. **`own`:** the person's own file, which they own or have licensed.
2. **`made`:** a bed made once for the account or the series and kept with it.
3. **No bed burned in.** A sound that is trending is chosen in the app at posting. Where a placement's app adds a sound and the profile burns in no bed, `cutroom package` writes that into the post's notes.

Under every profile but `calm` a bed with any other licence, or none, is refused before the render.

**Made music.** `hydra vault run ELEVENLABS_API_KEY -- cutroom music make "<what it should sound like>" --seconds 45 --dir DIR` asks ElevenLabs' music endpoint for an instrumental bed of 3 seconds to 10 minutes, keeps it in `DIR/music/` with what was asked and its beats and never asks twice for the same request. Without the key it ends with exit code 3 and the `hydra key` line. Inside Hydra, `route:music` names the generator and its price (`references/attention.md`). ElevenLabs' terms bar building a library of its music, so cutroom keeps no shared shelf of beds.

What suits a bed under a talk-like voice: sparse ambient electronic, felt piano, soft synth arpeggios, 70 to 100 beats a minute, no vocals, little energy between 1 and 4 kHz where the voice sits, ending on a resolved chord. Avoid corporate ukulele, trap, epic trailer drums, motivational swells and lo-fi study beats.

## How a bed is laid

- **Its beats.** `cutroom music beats track.wav` writes the tempo, every beat and the first beat of each bar into `track.beats.json` beside it. Each beat sits on its drum hit, read to the millisecond. Of the four ways to group the beats into bars, the one whose first beats weigh most in the low end and in the change of harmony is taken. Where the music ends (a fade, a ring after the last hit) is found by level.
- **A shorter track.** `cutroom music cut track.wav --seconds 30` keeps the track's opening and its ending and takes out whole bars between them, with the seam on a drum hit and a crossfade of a few milliseconds before it. It tracks the cut again and passes the seam when the beat across it keeps time; a seam that does not ends with exit code 4.
- **In the plan.** `music.file` is the bed, `music.beats` its beats file (found from the bed where the plan names none), `music.licence` whose it is. Under every profile but `calm` the bed starts with the picture, is ducked by the voice (`references/joins.md`) and ends on the last beat of a bar at the final frame, so the video stops on a finished phrase. A bed shorter than the video plays from its start, looped, fading over its last 2 s. Cut a longer track to length with `cutroom music cut` in place of that.
- **Beat anchors.** `"b16"` is the sixteenth beat of the plan's music as the bed is laid (`"b1"` the first). `"b16+0.1"` moves it. Any time of a plan may be one (`references/plan.md`). A beat the video does not play resolves to nothing, as a word the edit cut does.
- **A track as the spine** (`"spine": "music"`, under `promo`). The track is the clock. The edit is one part, `{"beats": [1, 65]}`, from a bar line to a bar line. Every cutaway starts on a beat anchor with no offset, so every cut is a beat. The video ends on a bar line or on the track's peak. A film is a build to one peak: a mystery or a promise on the first beat, escalation, the hit, a few seconds of payoff, then out, never a calming fade. Order clues from obscure to obvious and hold the answer until the music gives it.
- Never trust a transcriber's word times on singing. Pin a lyric hit to its beat and check it by transcribing a short stretch of the render around it.

## Sound effects

In this order:

1. **The kit of eight** that cutroom makes itself, which raises no licence question. `cutroom sfx --list` names them.
2. **A sound recorded** on the phone the footage came from.
3. **A made effect** from ElevenLabs, half a second to 30 seconds: `hydra vault run ELEVENLABS_API_KEY -- cutroom sfx make "<the sound>" [--seconds 1.5] --dir DIR`, kept in `DIR/sfx/`. Without the key it ends with exit code 3 and the `hydra key` line.

Each effect lands on its event's anchor, `"sfx": [{"at": "#5096", "file": "tick", "gain": -24}]` or `"at": "b16"`. None under the first words of the opening, none on caption pages, never a meme sound. If a sound would make someone look up from the captions, cut it.

| Sound | Pairs with | Timing | Gain under the voice |
|---|---|---|---|
| `whoosh-soft` | the layer, a headline, a zoom to a slide | starts 2 to 4 frames before the picture | -16 to -22 dB |
| `whoosh-long` | a whip or a section change | peaks on the cut | -16 to -22 dB |
| `tick` | a chip landing, a list item, a counter landing, a year stamped | on the landing frame | -20 to -26 dB |
| `pop-soft` | a badge or a chip appearing | on the frame | -20 to -26 dB |
| `thud-soft` | a takeover's last word, a reveal | exactly on the frame | -14 to -20 dB, rarely |
| `riser` | the 1.4 s into a reveal | ends on the reveal | -16 to -22 dB |
| `paper` | a quote card or a document card | on the card's rise | -20 to -26 dB |
| `marker` | an annotation drawing on a slide | with the stroke | -20 to -26 dB |

The profile's `effects` row caps how many a video takes. `cutroom plan` warns where a plan passes it.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The bed under the voice while words play | 12 LU | Torcoli and others, 2019 | `DUCK.underVoice` |
| Beats in a bar | 4 | the common time of a bed | `MUSIC.bar` |
| A seam passes when the beat across it is within the cut's median by | 5 ms | `cutroom music cut`'s own check | `MUSIC.seamMs` |
| The bed's last beat falls to the final frame by | 24 dB | 4 dB in 50 ms at 200 beats a minute | `DUCK.lastBeatDb` |
| `stream`: effects in a clip, at most | 2 | a starting value, on the reaction | `stream.effects.most` |
| `talk`: effects a minute, at most | 2 | a starting value, on graphics | `talk.effects.perMinute` |
| `ad`: effects a minute, at most | 3 | a few, a starting value | `ad.effects.perMinute` |
| `lecture`: effects a chapter, at most | 1 | a starting value | `lecture.effects.perChapter` |

Nothing measured says that effects, zooms or transitions hold viewers. Each profile carries a small budget and no more.
