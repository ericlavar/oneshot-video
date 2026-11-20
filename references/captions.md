# Captions

Captions are table stakes (about 80 percent of 13.5M clips exported from one clipping app use them). The difference is taste. What reads as premium is restraint with exact timing: one sans in two weights, mixed case, warm off-white with a soft shadow in place of a thick stroke, one accent word per page at most, pages laid out in advance so nothing jitters, entrances that slow as they land and shorter exits. What reads as cheap is the preset look every clipper ships: all-caps Montserrat or Komika with a 10 px black stroke, yellow and green on every other word, every word bouncing, emojis, captions over the face.

## Presets

Sizes are for a 1080x1920 frame (9:16) and a 1920x1080 frame (16:9). Fonts are local (Inter, Instrument Serif, Geist Mono; all under the SIL Open Font License). A clip draws its preset, `captions.preset`, with the opening's words in a preset of their own, `captions.opening` (below).

| preset | look | fits | avoid for |
|---|---|---|---|
| `lecture` | Inter 600, 58/48 px, 4 to 7 words, whole page visible, spoken words brighten from 60 percent, text-sized scrim | explainers, lecture excerpts, anything where a missed word loses the argument; the safe default for talks | nothing; it is the rail |
| `verdict` | Inter 800, 76/62 px, 1 to 3 words, chunk springs in (4.9 percent overshoot), one accent word | hot takes, contrarian claims, hooks, clips under 40 s, the word pages of `stream`, `ad` and `story` | stories over 30 s (fatiguing) |
| `fireside` | Inter 500, 62/50 px, 3 to 5 words, each word rises from its own timestamp, one Instrument Serif Italic word as the image | stories, anecdotes, "here is what happened" | lists |
| `index` | the lecture rail with a persistent item heading and a segmented progress bar | lists, frameworks, steps | single claims |
| `epigraph` | Instrument Serif Italic 72/56 px, words etch in slowly | reading a quote, a definition, a line from an essay | fast speech |
| `ledger` | Inter 600, speaker A left-aligned warm, speaker B right-aligned cool, slides in from the speaker's side | two-person exchanges, debates, Q&A | monologue |
| `dusk` | Inter 500 lowercase, 54/44 px, slow fades, no emphasis colour, clears on long pauses | reflective endings, philosophy, slow monologues | anything punchy |
| `karaoke` | Inter 700, 64/52 px, one accent box glides from word to word on a critically damped spring | energetic podcast clips, creators who want motion in the text | serious or sad material |
| `punch` | Inter 900, 92/72 px, two-word punches, one accent word | high-energy hooks; the loud option done without strokes | anything over 30 s |

Map by content: a hot take is `verdict`, a story `fireside`, an explainer `lecture`, a list `index`, a quote `epigraph`, two people `ledger`, a reflective ending `dusk`. The profile names its own default: `lecture` for `talk` and `lecture`, `verdict` for `stream`, `ad` and `story`. Under `promo` the captions are off unless the plan turns them on.

**The opening's words.** Under every profile built on `attention` (`stream`, `talk`, `ad`, `story`, `promo`) the opening's words are drawn large, in `verdict`: the pages whose first word starts inside the opening are drawn in it and from the first page that starts after the opening the clip's own preset takes over. The switch falls between two pages, so a page that starts inside the opening and runs past its end stays whole. `captions.opening` in a plan names another preset (or a Hydra caption id) and wins over the profile's; `null` draws the whole clip in its own preset. Where the clip's preset is the opening's, as under `stream`, the clip draws one preset. `calm` and `lecture` name none. Each preset keeps the band and the profile's smallest size.

**Hydra's caption ids** may stand in `captions.preset`: `caption:word-key` draws `verdict`, `caption:plain` draws `lecture` with the unspoken words at full strength. A moving accent is `karaoke`. `caption:native-sticker` is the layer's sticker, not a caption (`references/titles.md`).

## Placement

- **Under `calm`,** a plan that names no profile, each preset keeps its own baseline: the last line at y 1380 to 1440 of a 9:16 frame, inside x 72 to 1008, clear of the bottom 400 px (the platforms' buttons and text) and of the right 140 px below y 1100 (the like and share column). In the stage layout the captions sit at y 1480 over the speaker's chest.
- **Under every other profile** the captions stay inside the band a feed leaves free: clear of the top 14 percent, the bottom 35 percent and 6 percent at each side (`references/audiences.md`). The baseline sits at 65 percent of the height or above in every layout; the descenders and the box under the lowest line hang below it. A preset set smaller than the profile's smallest size is drawn at that size. `captions.band` and `captions.minPx` in a plan set either one again.
- **In `split`** the captions sit on the seam between the face and the game. **In `strip`** they sit under the picture.
- **16:9:** the baseline at y 984, at most 1500 px wide. In the stage layout they centre under the speaker shot.
- **Never over the face.** `cutroom check` reads each page against the face track.
- **Bright pictures** (a projector, a white wall, bright stock) need a scrim. Under a profile `cutroom render` measures the picture under each page and gives a page whose words would read too faintly a scrim dark enough to reach the contrast below. Under `calm` only `lecture` draws one; on a bright plate pick `lecture` or `karaoke`.

## Timing

Under every profile but `calm` each page is timed by the profile's `captionTiming` row. A page arrives just before its first word, never more than a frame after it. It stays long enough to read and half a second past its last word when nothing follows. A page that would end close to a cut ends on it. Where a page would be read too fast, its words and those of the pages beside it are split again until every page passes. Under `stream`, `ad` and `story` every page is a word page of one to three words: it stays at least a lone word's time, or for as long as its words take to say where they are said faster than the reading speed, since "the best speed for subtitles is the speed of the speech" (BBC Research, 2015). A sentence page (`talk`, `lecture`) keeps the page's shortest time and the reading speed. The opening's pages, where their preset holds one to three words a page as `verdict` does, are word pages under every profile, since a sentence page's shortest time for each would outrun the speech; each page arrives by its own preset's lead. Under `calm` each preset keeps its own lead and hold (0.6 s for `lecture`).

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The smallest caption on a 1,080-wide frame | 64 px | `DESIGN.md` 4.3 item 5 | `attention.captions.minPx` |
| The smallest caption under `stream` | 72 px | `DESIGN-2.md` 5.2 item 4 | `stream.captions.minPx` |
| The preset of the opening's words, under every profile built on `attention` | `verdict` | `DESIGN.md` 4.3 item 5 | `attention.captions.opening` |
| The opening, whose pages take that preset: the first seconds of the edit | 3 s | `DESIGN.md`'s words | `OPENING.seconds` |
| A page arrives before its first word, at most | 0.1 s | Netflix; the ITU's figures, by analogy | `CAPTION_TIMING.lead` |
| or after it, at most | 1 frame | Netflix | `CAPTION_TIMING.lateFrames` |
| A page stays past its last word when nothing follows | 0.5 s | Netflix | `CAPTION_TIMING.hold` |
| A page of one word stays at least | 0.3 s | Nishi and others, 2024 | `CAPTION_TIMING.word` |
| A page of words stays at least | 5/6 s | Netflix | `CAPTION_TIMING.page` |
| A page stays at most | 7 s | Netflix | `CAPTION_TIMING.max` |
| Reading speed in English, characters a second | 20 | Netflix | `CAPTION_TIMING.cps.en` |
| Reading speed in other languages, Croatian among them | 17 | Netflix | `CAPTION_TIMING.cps.default` |
| A page that would end this close to a cut ends on it | 0.5 s | Netflix | `CAPTION_TIMING.cut` |
| Contrast of the words against the picture under them, as a ratio to one, at least | 4.5 | WCAG 2.2, by analogy | `CAPTION_TIMING.contrast` |
| Words on a word page | 1 to 3 | `DESIGN-2.md` 4.2 | `PAGE_WORDS` |
| A full edit's subtitles under `lecture`, characters a line | 42 | Netflix's two lines of 42 | `lecture.subtitles.lineChars` |
| A full edit's subtitles under `calm`, characters a line | 44 | cutroom's own subtitles | `calm.subtitles.lineChars` |

`cutroom render` times every word again against the finished voice track, so the captions sit on the sound that ships. Every time is held in whole frames. A word the transcript gives no length still has its caption: the words the transcript stacks on one instant, where it could not place them, take turns from that instant in their order and are then timed again on the voice like every other word.

## Emphasis

At most one emphasised word per page and on at most about 20 percent of pages. Emphasise the word that carries the surprise or the claim: a number, a negation ("never", "only", "not"), a named concept, the contrast term. Never "AI" by reflex. `"accent"` colours the word; `"serif"` switches it to Instrument Serif Italic (the ironic word, a quoted phrase, an inner thought). Both go in `captions.emph` by word index.

## Words

- Captions show what was said, cleaned: fillers go (`um` and `uh` by themselves, "like" through `captions.drop` where it is noise), numbers as digits, names spelt right (fixed by index in `captions.fixes`), curly quotes, no dashes standing in for pauses.
- Every name, number and "not" is checked against the context before a render. Words marked `?` in the transcript are where the two transcribers disagreed.
- `captions.breaks` forces a page break after a word. `captions.zones` hides, moves or dims the captions over a span of one format (under a takeover, behind a word cut out of the speaker). Where zones overlap, the first one listed that holds a moment decides it, so a zone that hides goes before one that moves the captions over the whole clip.
- Lines and pages end where a phrase ends: viewers prefer it (Gerber-Morón and Szarkowska, 2018).

## Inside the renderer

- `renderer/src/captions/layout.ts` groups words into pages on breath and clause (a pause over the preset's threshold, a sentence end, a clause opener past the target length, a character budget), balances two-line pages without orphans and measures every word once with the real font, so words never reflow when they light up.
- `renderer/src/captions/Captions.tsx` animates transform and opacity only. Exits are hard cuts when the next page follows at once and fades otherwise.
- A new preset goes in `renderer/src/captions/presets.ts`: one family, two weights, one accent.
