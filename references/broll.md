# B-roll: a picture laid over the voice

B-roll is any picture laid over the voice in place of the main camera: a page of the speaker's deck, a graphic, a screen, stock footage, a still. Editors place it on the words that matter. In 1,100 video blogs a cutaway ran between half a second and 8 seconds. For 73 percent of the cutaways editors inserted, the word that named the picture was spoken within a second of its start (Huber and others, CHI 2019, Adobe's researchers). Videos whose B-roll followed the words were rated higher by 580 raters (2.9 against 2.6). Clips laid at fixed intervals were rated worst. Where a language model placed B-roll, the failures were a cutaway over footage that mattered, a cutaway where creators did not want one, styles that clashed and pictures the tool never looked at (Huh and others, 2025). So a session marks where a picture helps, looks at every candidate before using it, places each cutaway by its word and writes every file's licence into the credits.

How much B-roll a video takes is its profile's `B-roll` row (`references/audiences.md`): none under `stream`, about an eighth of the runtime under `talk`, densely under `ad`, wall to wall under `story` and `promo`, graphics on what is said under `lecture`. Under `calm` the plan's `broll` list is neither drawn nor checked.

## Where each picture comes from, in this order

1. **The source's own material:** a page of the speaker's deck (`cutroom stock deck deck.pdf --out DIR/assets/`), the screen recording, another camera, a frame from elsewhere in the recording (`cutroom stock frame VIDEO SECONDS --out DIR/assets/still.jpg`).
2. **A graphic made from what was said:** a number, a quote, a comparison, a name (`references/graphics.md`). A number always gets a graphic, never stock.
3. **The real thing, filmed:** a Mac window recorded, or a web page or a post drawn in a browser and filmed with its date showing. A post is shown as its embed, as X's own rule asks.
4. **Stock video,** through `cutroom stock`.
5. **A still** with a slow move across it.
6. **A generated shot,** only through Hydra's `video-route`, which owns the models and their prices. cutroom takes the file.

## The stock sources

`cutroom stock search` asks every source that can answer and returns each candidate in one shape: its id, its source, its page, its maker, its licence, the credit its licence asks for, its size, its length, its frame rate where known and a small picture.

| Source | Gives | Key and limits | Licence, as its own page reads | What cutroom does |
|---|---|---|---|---|
| Pexels | video and stills, with a filter for upright, wide or square | `PEXELS_API_KEY`, free; 200 requests an hour, 20,000 a month | free for commercial use and ads, no credit required; not to show identifiable people "in a bad light", not as a trademark, no implied endorsement | the first source for video; it reads the remaining-requests header and says when a job would pass the limit |
| Pixabay | video and stills, with tags | `PIXABAY_API_KEY`, free; 100 requests a minute; answers cached for 24 hours and files downloaded, never linked | free, no credit; no commercial use of a recognisable trademark or brand; no promise that consents were obtained | the second source; its answers are kept in the project for 24 hours |
| Coverr | video with titles, tags and an upright flag | `COVERR_API_KEY`, free at 50 requests an hour with a credit to Coverr and the maker, or $24 a month | commercial use, ads and client work; no training of models | used where a key exists; on the free tier the credit goes into the post |
| Wikimedia Commons | video and stills of named people, places and history | none | per file; the answer gives each file's licence | only public domain, CC0 or CC BY; the credit goes into the post and `cutroom package` stops without it |
| NASA | video, stills and sound | none | generally free of copyright; no implied endorsement; current astronauts never in an ad | used for space and Earth; left out of the `ad` profile |
| Internet Archive | old films, the Prelinger collection among them | none | per item, often unstated | only items whose licence is stated |
| Openverse | stills under Creative Commons, each with a credit line | none; 20 requests a minute, 200 a day | per file, with no promise that a licence is right | stills only, filtered to commercial use |

A search that would use a missing key still asks every other source, writes what they gave, prints the `hydra key` line for each missing key and ends with exit code 3. Run each keyed search through Hydra's vault: `cutroom keys DIR` prints the prefix, as `hydra vault run PEXELS_API_KEY PIXABAY_API_KEY -- cutroom stock search "welder sparks factory" --dir DIR --upright`. Without Hydra the same names are read from the environment or from `~/.config/cutroom/keys.env`.

`cutroom stock get` fetches the copy an Openverse answer links to, at most 1,024 px on its long side (Flickr's large copy for most of its pictures), even where `cutroom stock search` lists the original's size, as it does for rawpixel's. On 9:16 such a copy fills the frame only when upright and is then enlarged nearly to the limit, which leaves room for its own move (both in the table below) through about a `talk`'s shortest cutaway when it is 3:2, longer when it is closer to square and less when it is narrower: `cutroom plan` warns of a still that runs longer than its room; a longer slot takes a video or a larger still.

**Left out, each for a reason on its own page.** Unsplash: its rules require a picture shown from Unsplash's own address and "non-automated" use, which a picture burned into a video cannot meet. GIPHY and Tenor: GIPHY forbids keeping copies of its media and Tenor takes no new API clients; most reaction GIFs are stills of films nobody licensed for an ad, so a reaction comes from the footage or from stock. A game under a split screen: Mojang's rules bar Minecraft gameplay from promoting anything unrelated to Minecraft and Rockstar's and Epic's say much the same, so a `stream` clip uses the footage its campaign's brief licenses. Storyblocks, Shutterstock and Getty are paid by contract; Storyblocks' API licence covers paid ads and brings music, so it is the one to add when a company's volume asks for it.

## How a cutaway is chosen and placed

1. **Find the slots.** Read the resolved edit and mark a slot where one of three things is true: the words name something a camera could film (a place, an object, an action, a trade, a time in history); two pieces of one shot meet with too little change of framing to hide the join; the picture has stood still past the profile's pace. `cutroom plan PLAN --slots` lists the last two kinds, each with its sentence. Abstract words get no stock. A number gets a graphic.
2. **Write what the picture shows.** Each slot gets `shows`, a plain description such as "a welder at work, sparks, close", in the words someone who uploaded the clip would have tagged it with, never the spoken phrase. `also` holds two other ways to ask for it.
3. **Search.** `cutroom stock search "<shows>" --dir DIR [--upright|--wide|--square] [--sources nasa,archive,openverse] [--n 20]`, two to five searches a slot. It writes `DIR/stock/<what>.json`.
4. **Look before using.** `cutroom stock sheet DIR/stock/<what>.json` lays 10 to 30 candidates on one sheet: read it and pick by the frame. `cutroom stock frames ID --dir DIR` shows one clip every few seconds: the in-point goes where the motion has already begun. A clip named for a place shows that place only when a landmark is in the frame (a search for Boston returned Prague and Philadelphia).
5. **Three checks on the pick.** A slot whose line is about something bad (a failure, a debt, an illness, a crime) takes a picture with no recognisable face. No clip whose subject is a logo or a branded product. One look for the whole video: its cutaways come from the same kind of camera and light.
6. **Fetch and fit.** `cutroom stock get ID --dir DIR [--from S] [--seconds N]` takes the file that covers the frame at the video's frame rate or twice it, keeps the span it needs, makes it silent, brings it to the video's rate and toward the main picture's brightness and colour. It writes `DIR/stock/<id>.mp4` (a still as `DIR/stock/<id>.jpg`, whole, for its move) and the file's line in `DIR/credits.json`. `cutroom render` crops each format's shape from the original it kept.
7. **Place it by its word.** A cutaway starts within a second of the word it shows, ends between words and never covers the opening line, the last line or the payoff (a cold open's pulled line, both times it plays). The voice runs on under it.

## In the plan

A cutaway is one entry of `broll`, placed once and drawn in every format of the plan:

```json
"broll": [
  {"at": "#5120", "for": 2.8, "shows": "a welder at work, sparks, close", "also": ["welding sparks", "metal worker welding"],
   "src": "stock/pexels-31081011.mp4", "in": 4.0, "slot": "s3"},
  {"at": "#6012-0.4", "for": 3.0, "shows": "a crowd crossing a street", "src": "stock/openverse-....jpg",
   "move": {"from": [0.3, 0.5], "to": [0.6, 0.5], "zoom": 1.1}, "slot": "s5"},
  {"at": "#6100", "for": 2.5, "graphic": "Slam", "props": {"text": "1859", "at": "#6101"}, "shows": "the year 1859", "slot": "s6", "whip": "right"}
]
```

- `at` is the word it shows; `"#6012-0.4"` starts on a cut 0.4 s before it. It runs `for` seconds. Under `story` and `promo` an entry with no `for` runs to the next one's start and the last to the end, so the picture is never empty.
- `src` is a file `cutroom stock get` fetched, or the source's own picture. A video starts `in` seconds into its file. A still moves as `move` says: `from` and `to` are the centre of what shows at the start and at the end, in shares of the still. Its `zoom` is how much larger than its box it is drawn. Without a `move` it pans slowly along the side it overflows most.
- `graphic` in place of `src` draws a component in the cutaway's box (`references/graphics.md`); `whip` has it enter with the kit's Whip.
- **Where it sits.** The whole frame where the camera fills it, the picture's box in `strip`, the game's part in `split` (the streamer's face stays on screen).
- A plan whose spine is a track starts every cutaway on a beat anchor (`"b17"`) with no offset (`references/music.md`).

`cutroom plan` checks every entry against the profile's row and ends with exit code 4 where one breaks a rule. `cutroom render` stops on a file too small for its box, with its size, the box's and the way out.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| A cutaway starts after the word it shows, within | 1 s | Huber and others, CHI 2019: 73 percent within a second | `BROLL.word` |
| A cutaway in a `talk` runs | 2 to 4 s | `DESIGN-2.md` 6.1 item 7 | `talk.broll.each` |
| The cutaways of a `talk` cover about, of the runtime | 12.5 percent | Huber and others: experts covered 13.2 percent | `talk.broll.share` |
| A cutaway in a `story` runs | 2 to 4 s | the CHI study's mean of 3.7 s and Hydra's generated stories | `story.broll.each` |
| A `story`'s cutaways cover | 100 percent | wall to wall | `story.broll.share` |
| A `stream`'s cutaways cover | 0 percent | a second picture only as a comparison | `stream.broll.share` |
| A `lecture`'s graphics stay | 6 to 20 s | cutroom's full edits | `lecture.broll.each` |
| No cutaway shorter than | 1.2 s | the shortest piece | `BROLL.shortest` |
| `cutroom plan` warns where the cutaways cover more than the share by | 1.5 | a starting value | `BROLL.over` |
| A still's own move crosses, of its box's width a second | 0.12 | a starting value under the limit | `BROLL.still` |
| No move faster, of the width a second, than | 1/7 | RED | `BROLL.moveMax` |
| A file is never enlarged past | 2 times | cutroom's own rule | `BROLL.enlargeMax` |
| A video's first five frames from `in` change, in grey levels of 255, by at least | 1.0 | the cut report's motion line | `BROLL.motion` |

## The credits

Every file `cutroom stock get` fetches is written into `DIR/credits.json` with its source, its page, its maker, its licence and the day. `cutroom package` writes `credits.txt` from it for each clip, with a line for every fetched file the clip uses. Where a licence requires a credit, the line goes into the post's copy too. `cutroom package` stops when one is missing.

## How it is judged

The cut report checks each cutaway: it starts within a second of its word, its first five frames move and it repeats no frame (`references/review.md`). `cutroom check` writes `renders/<id>-<format>.broll.jpg`, the middle frame of every cutaway with no captions over it, labelled with its slot. A fresh session reads that sheet without the words and says what each shows. An answer that differs from the slot's `shows` sends the slot back. A model's reading of B-roll agreed with most human raters 80.6 percent of the time in the one study that tested it, so this is a filter and never the last word.
