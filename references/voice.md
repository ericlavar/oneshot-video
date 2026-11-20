# Voice: a narration with the time of every word

`cutroom voice` speaks a script line by line and writes the time of every word, so a narration can be a video's spine: its clock, the way a recording's words are a clip's.

## When a video gets a narrator

- A `story` and some ads have no speech worth keeping, so the narration is the spine (`"spine": "voice"`).
- A clip of footage with no words can carry one spoken line as its layer, since Instagram counts a voice that says what the footage means as an addition.
- A `talk` or a `lecture` never gets one: the speaker's words are the content. cutroom never replaces a speaker's own words.

## The script

`voice.script` in the plan holds the lines, one or two sentences a line, each with an `id`. Write numbers as they should be said ("eighteen fifty-nine"). Put each name and how it is said in `voice.names`, one word each. A line's `pause` is the silence after it, where it differs from the profile's. A pause and the quiet at the edges of its lines make one silence, which stays under the 0.4 s every feed profile calls dead. Put the claim or the number in the first sentence.

```json
"voice": {"script": [{"id": "l1", "text": "In eighteen fifty-nine Baudelaire called the camera the refuge of failed painters."},
                     {"id": "l2", "text": "He was wrong about what it would do.", "pause": 0.2}],
          "names": {"Baudelaire": "bode-LAIR"},
          "narrator": {"id": "<voice id>", "name": "<name>", "chosen": "2026-11-19"}}
```

## How it runs

1. **A draft voice first, with no key.** `cutroom voice DIR/clips/ID --draft` speaks every line with the Mac's own `say` and times its words with the transcriber cutroom already has. It writes `voice.wav`, `voice.words.json` (in a transcript's shape, so `"#12"` names its twelfth word) and `voice.transcript.txt` beside the plan. It marks the plan `voice.synthetic`. Build the picture, the B-roll and the captions on the draft. Every time in the plan is a word, so when the real voice arrives the plan times itself again and nothing is moved by hand.
2. **The narrator.** `hydra vault run ELEVENLABS_API_KEY -- cutroom voice find "warm documentary narrator" [--language en] [--n 10]` searches ElevenLabs' shared library. It warns where a voice's owner has set a date after which it stops, has set no notice period or charges more than the model's price. One voice serves one account: write it in `voice.narrator` with the day it was chosen. cutroom holds no voice id of its own, since ElevenLabs ends its default voices on 31 December 2026. Inside Hydra, `video-route`'s `route:voice` names the model and the voice (`references/attention.md`).
3. **The real voice.** `hydra vault run ELEVENLABS_API_KEY -- cutroom voice DIR/clips/ID` sends each line to ElevenLabs' text to speech with timestamps and folds the time of every character into the script's words. Each request carries the ids of the lines before it where the model allows, which keeps the tone across lines. The model is the first of the profile's list that ElevenLabs' own model list holds on the day. The MP3 at 192 kbps is brought to 48 kHz. Then run `cutroom plan` again: the plan as written stays and only its resolved times move.
4. **It is checked by ear, in code.** Each made line is transcribed on the Mac and compared with the script word for word. A line that differs is made again, up to three makes, then it is a warning and the verb ends with exit code 4. A draft line that differs is a warning at once, since `say` makes the same sound every time. Each line is trimmed to its sound and brought to one level.
5. **It is kept by its content.** A line is kept in `voice/` beside the plan under the hash of its text, its voice, its model, its settings and its format, so a changed line costs that line alone and a second run costs nothing. To make a kept line again, delete its two files.

Without the key `cutroom voice` speaks the draft, prints the `hydra key` line that asks for the key and ends with exit code 3. Run that line in the background and go on with the draft.

**A performed line.** Where the delivery is the point, a person reads the line into a phone and ElevenLabs' voice changer turns the read into the narrator's voice with the timing kept: `cutroom voice --from read.m4a --dir DIR/clips/ID [--voice ID] [--out FILE]`. It writes a file of its own, which no line of `voice.script` takes.

**A stream's songs.** A campaign's brief can ask for the game's radio to be muted. `cutroom voice isolate clip.mp4 --dir DIR` keeps the streamer's voice with ElevenLabs' voice isolator. Without the key it runs the Mac's `rnn` cleaning chain, a rougher version, then ends with exit code 3.

## What it costs

On 18 November 2026 ElevenLabs' documentation named `eleven_v4` and `eleven_multilingual_v2` for narrating video, both at $0.08 for 1,000 characters through the API, so a 40-second story of about 100 words costs about five cents. The voice changer and the isolator cost $0.12 a minute. ElevenLabs gives MP3 at 192 kbps from its Creator plan up.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| Each line's loudness while its words play | -20 LUFS | brought up with the mix to the profile's target | `NARRATION.level` |
| with no sample above | -1 dBFS | the mix's headroom | `NARRATION.peak` |
| Silence before the first line | 0.3 s | room for the edit's head to find its quiet point | `NARRATION.lead` |
| Silence after a line whose script names none | 0.3 s | under the feed profiles' dead silence with both edges | `NARRATION.pause` |
| Kept before a line's first sound and after its last | 30 ms | a clean edge | `NARRATION.edge` |
| Makes of a line, at most, until it equals the script | 3 | `DESIGN-2.md` 6.3 | `NARRATION.tries` |
| The models, the first that ElevenLabs lists on the day | `eleven_v4`, `eleven_multilingual_v2` | ElevenLabs' documentation, 18 November 2026 | `NARRATION.models` |
| The voice changer's model | `eleven_multilingual_sts_v2` | ElevenLabs' documentation | `NARRATION.changer` |
| The Mac's own draft voice | `Samantha` | every Mac has it | `NARRATION.draft` |
| A silence between two words of a narration, never as long as | 0.4 s | the opening report's dead silence | `story.openingReport.silenceMin` |

## What the licence and the platforms ask

- ElevenLabs gives commercial use from its Starter plan up. What was made on a paid plan stays usable after the plan ends. Its free plan gives none.
- cutroom makes no clone of anyone's voice.
- Meta asks for its AI label on "realistic-sounding audio that was digitally created". So every video with a made voice carries `"voice": "synthetic"` in its `row.json`, which tells whoever posts it to set Meta's label. `cutroom voice` writes `voice.synthetic` into the plan and `cutroom package` carries it into the row.
- What is known about a made voice and viewers is thin: in one survey of 1,300 people, trust fell 27 percent when listeners were told to expect an AI voice. Human voices labelled as AI lost as much (Studio Resonate, an audio-advertising agency; not peer reviewed). Where a real host exists, host against narrator is a choice to test with two arms.
