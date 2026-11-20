# Review: the critic, the two reports and the viewer

A video is looked at three ways before anyone posts it: a fresh-eyes critic reads its stills before the render, the two reports measure the render and a fresh viewer judges it as the brief's viewer. One fresh session judges once; its words are kept as written and what it finds is fixed by cause.

Keep `DIR/review/KEEP.md`, a list of the moments the person or a reader praised. Check every fix against it: a change that removes a praised moment needs the person's yes.

## The critic, before the render

Spawn a fresh session (an agent with no other context) with only the stills of `cutroom stills`, the edit as `cutroom plan` printed it, the plan and this checklist. It did not make the clip. It answers each question yes or no and, for every no, names the frame or the line and the fix. Short and specific.

**The moment**
1. Does the first sentence make sense to a stranger? Do the first frame and the layer make them want the next 3 seconds?
2. Does the clip end after its payoff lands, on a finished sentence?
3. Is anything important missing between parts (a qualifier, a negation, a number, the setup of a joke)?
4. Does the text on screen say only what the speaker said?

**The picture**
5. Is the speaker's face clear of captions and graphics in every still?
6. Is the framing steady, with the face near the centre on 9:16, headroom above it and the eyes about a third down?
7. Is anything soft enough to notice (a crop enlarged past twice)?
8. Is any slide cropped, or shown as a washed-out projection where the deck page exists?
9. Is the first frame a good thumbnail: the layer fully drawn, the face visible, nothing half-animated?
10. In wide shots, does anything on a slide or a screen say what the speaker did not (a number, a popup, the answer to a reveal)?
11. Does each cutaway show what its slot's `shows` says, with no logo and no recognisable face on a line about something bad?

**Text**
12. Mixed case, one family with at most one serif word, two weights?
13. At most one accent word per caption page, on under a fifth of pages?
14. Any misspelt name, wrong number, leftover filler or broken word ("self- driving")?
15. Is everything inside the frame's free area: on 9:16 under a profile, clear of the top 14 percent, the bottom 35 percent and 6 percent at each side, where a caption's lowest baseline sits on 65 percent of the height or above and its descenders and box may hang below it; under `calm`, inside x 72 to 1008 and y 160 to 1520 with nothing under the right-side buttons?
16. Any text too small to read on a phone?

**Motion and sound**
17. At most one overlay besides the captions at a time? One spent moment in the clip?
18. Does something change inside the profile's pace, with nothing strobing faster than 2 s?
19. Are the effects inside the profile's budget, quiet and never on a caption? Is a bed well under the voice, or absent?

**Honesty**
20. Are claims about named people flagged as commentary, quotes verbatim and private people unnamed?
21. Would a careful editor at a serious channel call any of it cringe? If so, what?

It replies PASS or FIX, then the numbered issues with the fix for each.

## The two reports, on the render

`cutroom check DIR/clips/ID --format 9x16` probes the file (its streams, loudness, black or frozen frames, long silences, captions against the face track), then runs two reports judged under the plan's profile (`--judge PROFILE` judges under another). It writes `renders/<id>-<format>.qa.json`, the opening report `renders/<id>-<format>.attention.json`, the cut report `renders/<id>-<format>.cut.json` and, where the clip has cutaways, `renders/<id>-<format>.broll.jpg`, the middle frame of each. It writes a contact sheet `renders/<id>-<format>.sheet.jpg` where ffmpeg has its `drawtext` filter; Homebrew's ffmpeg has none, so on such a Mac read stills from `cutroom stills` in its place. It ends with 1 where a check fails and 4 where a judged line warns. Under `calm` the reports print their values and judge nothing.

These lines measure whether an opening has its shape and whether an edit is clean. A clean edit of a dull moment is still dull, which is why the moment and the opening come first. They predict nothing by themselves: the platforms' own numbers judge.

**The opening report** (`DESIGN.md` 4.4). The feed profiles judge the layer at the sticker's smallest size. `stream` judges no changes of picture, since the game moves by itself; `story` judges no face; a full edit judges its own pace.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The first word has started by | 0.4 s | Hydra's hook rule 2 | `OPENING_REPORT.firstWord` |
| Words spoken in the first 3 s, at least | 6 | the three-second window Instagram reports | `OPENING_REPORT.wordsBy3s` |
| The layer on frame 0, its type at least | 72 px | the sticker's smallest size | `FEED_OPENING_REPORT.layerMinPx` |
| The layer's words, at most | 10 | `DESIGN.md` 2.4 | `OPENING_REPORT.layerMaxWords` |
| The face on frame 0, of the frame's width, at least | 18 percent | `DESIGN.md` 2.7 and Hydra's hook rule 1 | `OPENING_REPORT.faceMinFrac` |
| The picture first changes by | 3 s | the profile's pace | `OPENING_REPORT.firstChange` |
| The longest still stretch that starts in the opening | 3 s | the profile's pace | `OPENING_REPORT.stillFirst8` |
| The longest still stretch after it | 6.5 s | the profile's pace | `OPENING_REPORT.stillAfter` |
| A silence is sound under | -45 dB | Hydra's measure of saved reels | `OPENING_REPORT.silenceDb` |
| for at least | 0.4 s | Hydra's measure of saved reels | `OPENING_REPORT.silenceMin` |
| Speech with a caption on screen, at least | 95 percent | Hydra's read-back | `OPENING_REPORT.captionCover` |
| The camera's enlargement of the source, at most | 2 times | cutroom's own rule | `OPENING_REPORT.enlargeMax` |
| The end after the last word, at most | 0.8 s | `DESIGN.md` 4.2 item 3 | `OPENING_REPORT.endAfterWord` |

**The cut report** (`DESIGN-2.md` 5.4). Each line is measured on the render, the plan and its camera file (`references/joins.md` gives the rules it measures).

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| Sound at a join falls under the floor each side by at most | 3 dB | Smith and Martin-Portugues Santacreu, 2017 | `CUT_REPORT.joinFloorDb` |
| Of the planned words, Whisper hears around each join at least | 80 percent | cutroom's own rule for full edits | `CUT_REPORT.joinHeard` |
| The planned words of a join: the three each side that lie within | 2 s of it | cutroom's own rule; a join with none has no word to damage | `CUT_REPORT.joinReach` |
| The bed under speech | 10 to 16 LU | Torcoli and others, 2019 | `CUT_REPORT.bedBelow` |
| The file's loudness within its target by | 1 LU | `DESIGN-2.md` 5.4 | `CUT_REPORT.lufsTol` |
| The file's true peak, at most | -1 dBTP | Spotify's published figure | `CUT_REPORT.truePeak` |
| The loudest three seconds above the target, at most | 5 LU | EBU R128 s1 | `CUT_REPORT.loudest3s` |
| Sound against picture, within | 1 frame | ITU-R BT.1359 | `CUT_REPORT.syncFrames` |
| A cut inside one camera changes the size by at least | 15 percent | Craft | `CUT_REPORT.framing` |
| The shortest piece | 1.2 s | cutroom's `minRun` | `CUT_REPORT.shortest` |
| A cutaway's first five frames change, in grey levels, by at least | 1.0 | Smith and Henderson, 2008 | `CUT_REPORT.brollMotion` |
| Repeated frames inside an insert | 0 | YouTube Help on frame rates | `CUT_REPORT.repeats` |
| The fastest move, of the width a second | 1/7 | RED | `CUT_REPORT.moveMax` |
| Caption reading speed in English, characters a second, at most | 20 | Netflix | `CUT_REPORT.captionCps.en` |
| Caption contrast, as a ratio to one, at least | 4.5 | WCAG 2.2, by analogy | `CUT_REPORT.contrast` |
| A cutaway starts after its word within | 1 s | Huber and others, CHI 2019 | `CUT_REPORT.brollWord` |

## The viewer, after the render

One fresh session judges the finished videos as the brief's viewer. It is told who it is with the brief's own `viewer` sentence and sees only its folder. It follows Hydra's `the-cut/references/video-bar.md`, How a video is seen, where Hydra is on the Mac (`references/attention.md`).

- **What it gets.** For each clip: a sheet of the first five seconds, a frame every half second, set inside the placement's frame at a phone's width; a frame at every change of picture; three frames each side of every cut; the middle frame of every cutaway; the first frame among first frames of real posts of that kind.
- **Sound off first.** From the sheets alone it says what the clip is about after one second and after three, who it is for, at which half second it would swipe and why and which cuts jar.
- **Then the words and the sound as numbers:** the words with their times, the loudness, any silence and the bed's level against the voice from the cut report.
- **Then the choice.** Where there are versions to compare, it ranks them in one line each.

A session reads frames and numbers and hears nothing. Half of what "smooth" means is sound. Where it matters, two people who match the viewer watch on a phone with the sound on and say where a cut or a sound jarred. Nothing waits for them.
