# Audiences: who watches and where

Every job starts from who will watch. `cutroom brief` writes it down once in `DIR/brief.json`: the `viewer` sentence, the placements, the job and the profile. A profile is who watches. A placement is where a file is posted. A clip of a talk for LinkedIn and the same clip for Shorts share a profile and differ in their placement.

Every number on this page lives in one table, `cutroom/profiles.py`. `cutroom profiles` prints all of it (`--json` for one object). A value written in a plan wins over its profile's. A plan that names no profile is read under `calm`, which holds the values cutroom draws with where no audience is named: the cut points, the camera, the captions and the mix described as `calm`'s in `references/joins.md`. `attention` holds `DESIGN.md`'s rules for the opening, the layer and the caption band. The five feed profiles (`stream`, `talk`, `ad`, `story`, `promo`) start from `attention`, so those rules hold in all of them. `lecture` starts from `calm`.

## How the profile is chosen

`cutroom brief` takes the first of these that answers and writes why in `brief.json`:

1. **The caller says.** A Hydra skill passes the profile's name with its form (`--profile stream` from `clip-rewards`). Wherever the form's card names a value (a length, a layout, an ending), the card wins.
2. **The person says.** "For LinkedIn" is a placement. "My talk" is `talk`. "The whole lecture" is `lecture`. A clip of the person's own talk takes `talk`.
3. **The footage says.** No recording and a script is `story`. No recording and a song is `promo`. Several files of one event with a request for the whole of it is `lecture`. A small face that stays in one corner while the rest of the frame moves is `stream`. One face that speaks most of the time is `talk`. A conversation is `talk` with two speakers.
4. **One question,** only where two profiles still fit and a person is at the Mac. It names both, the likelier first. On a lane with nobody at the Mac the likelier one is taken and `brief.json` says why.

## The profiles

| | `stream` | `talk` | `ad` | `story` | `promo` | `lecture` |
|---|---|---|---|---|---|---|
| Who watches | A fan of the game or the streamer, scrolling | People who follow ideas, many with the sound off | A stranger who did not ask to see it | A curious scroller, with no face on screen | A room or a feed, led by music | Someone who chose the whole talk |
| Job | cut | cut | cut or make | make | make | edit |
| Usual placements | `shorts`, `tiktok`, `reels` | `linkedin`, `x`, `shorts`, `reels` | `reels-ad`, `tiktok-ad` | `shorts`, `reels`, `tiktok` | `screen`, `youtube`, the feeds | `youtube` |
| Length | 15 to 40 s, or the brief's | 30 to 75 s | 15 to 34 s | 25 to 50 s | 15 to 90 s | the talk, cut tight |
| Spine | the streamer's speech, with the loud seconds as marks | the speaker's words | a take's words or a narration | a narration | a music track | the speaker's words |
| Opening | the reaction first, always a cold open | the strongest line first | Hydra's five hook rules; the form says when the product is named | the claim or the number in the first sentence, over a picture already moving | a mystery or a promise on the first beat | a teaser of three or four lines, the title, then the first claim before 30 s |
| Layout | `split`, the face above the game | `speaker`, `stage` or `strip` | the form's | B-roll throughout | B-roll and graphics throughout | the multicam director's |
| The picture changes at least every | the game moves by itself; one punch-in on the face at the reaction | 3 s in the first 8, then 6 s | 1.3 to 3 s | 2 to 4 s | the beat | 6 to 14 s, on sentence ends |
| Pauses cut when longer than | 0.35 s in the first 8 s, then 0.5 s | 0.45 s, then 0.7 s | 0.35 s | the narration sets them | none | 0.7 s |
| Captions | one to three words, the key word coloured, on the seam, 72 px or more | a sentence at a time with one key word; the opening's words large | one to three words | one to three words | none, or the lyric | sentence subtitles, two lines |
| Layer | who this is and what is at stake, held for the whole clip | the claim, the number or the stake, held 3 s | the form's sticker | the title line, on frame 0 | the brand, at the start and the end | the title card |
| B-roll | none; a second picture only as a comparison | the speaker's own slides first, stock where the words are literal, about an eighth of the runtime | the product's own screens first, then stock, densely | wall to wall | wall to wall | graphics on what is said, 6 to 20 s each |
| Voice | the streamer's | the speaker's | the host's take or a narrator | a narrator, one per account | none, or one line | the speaker's |
| Bed | the stream's own sound | the room's own tone | music, 12 LU under the voice | music, 12 LU under the voice | the track itself | none; music under the teaser and the title |
| Effects | two at most, on the reaction | two a minute at most, on graphics | a few a minute, on events | on the picture changes that matter | on the hits | one a chapter at most |
| Loudness | -14 LUFS | -14 LUFS | -17 LUFS | -14 LUFS | -14 LUFS | -14 LUFS |
| Ending | the beat after the reaction; a loop is a slot | the finished sentence and its beat | the form's ending | the last line, on a bar of the bed | its peak | the last 20 s kept clear for YouTube's end screen |
| Frame rate | the stream's, up to 60 | 30 | 30 | 30 | 30 | the camera's |

## Where each profile's values come from

Each line names the source and what its publisher gains, where it gains anything. A value that rests on one job or on nothing measured is a starting value: the rows of posted videos move it.

- **`attention`.** DESIGN.md 4.1 to 4.4: Hydra's five hook rules, Meta's zone for Reels, Hydra's caption ids and `caption:native-sticker`, the platforms' own pages on the first seconds
- **`stream`.** Clipping campaigns' briefs ask for 9:16, 15 to 60 seconds, captions burned in and "the streamer's face above the gameplay". Twitch's own clips run 5 to 60 seconds. Reactions drew more than explanations in the one comparison that exists (three streamers' reactions at 9.8 million views against 4.3 million for the largest breakdown). Nothing else is measured about gaming clips: no platform publishes how length, a face box or a reaction cut moves their views, so the length band and the two effects are starting values that the rows' results move. A stream recorded at 60 frames a second stays at 60, since YouTube asks for the rate a video was recorded at and a game's motion is its picture.
- **`talk`.** LinkedIn's own marketing blog says 92 percent of mobile viewers watch with the sound off, asks for under two minutes and says to "make the first six seconds count" (through Social Media Today, 5 June 2025; LinkedIn sells ads). Its ads page asks for "the most impactful content in the first 10 seconds". Word-by-word captions cost a little understanding: in the one study, words shown one at a time gave comprehension "similar, but slightly inferior" with a higher load on the viewer (Nishi and others, 2024, 12 and 18 participants), so a talk, where a missed word loses the argument, keeps sentence captions. Experts who added B-roll to talking videos covered 13.2 percent of the runtime (Huber and others, CHI 2019), which is the eighth in the table.
- **`ad`.** TikTok recommends 21 to 34 seconds for most ads and LinkedIn 15 to 30. Hydra measured a set of saved ads at a cut every 1.3 to 3 seconds and at -17 to -19 LUFS. What an ad says and when it names its product is Hydra's form card. The profile holds the mechanics under it.
- **`story`.** In the same CHI study the mean inserted clip ran 3.7 seconds. Videos whose B-roll followed the words were rated higher by 580 raters (2.9 against 2.6). The band of 2 to 4 seconds comes from there and from Hydra's measurement of generated stories.
- **`promo`.** Craft rules for a film led by music: a build to one peak, cuts on whole bars, an ending on the peak. They are craft, not a measurement.
- **`lecture`.** YouTube measures a video's intro as the share still watching after 30 seconds and says of a dip: "consider introducing the compelling content earlier". In 6.9 million viewing sessions on edX, median watching stopped by six minutes whatever the length, videos that alternated the speaker with slides held better than slides alone and editors' removal of fillers and pauses is the paper's own advice (Guo, Kim and Rubin, 2014; a later Stanford study found the six-minute rule too simple for courses taken for credit). So the teaser and the first claim sit inside 30 seconds and a chapter starts every three to eight minutes.

`calm` is how cutroom draws where no audience is named: its cut points, its camera and its mix as `references/joins.md` gives them for `calm`, the `HookBar` card and the caption presets' own sizes (`references/captions.md`).

## The numbers every feed profile shares

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| Kept clear at the top of an upright frame | 14 percent | Meta's Ads Guide for Reels, the only zone a platform prints | `ZONE.top` |
| Kept clear at the bottom | 35 percent | Meta's Ads Guide for Reels | `ZONE.bottom` |
| Kept clear at each side | 6 percent | Meta's Ads Guide for Reels | `ZONE.side` |
| The opening, where pauses and pace are held tighter | 8 s | `DESIGN.md` 4.2 and 4.3 | `FIRST` |
| Loudness of a feed video | -14 LUFS | Spotify's published target, which mastering engineers also measure YouTube playing at | `talk.loudness.lufs` |
| Loudness of an ad | -17 LUFS | the paid reels Hydra measured, at -17 to -19 | `ad.loudness.lufs` |
| True peak, held by the limiter in the file as encoded | -2 dBTP | cutroom measured the AAC encoder lifting a sharp clap by 0.9 dB | `talk.loudness.truePeak` |
| The loudest three seconds above the target, at most | 5 LU | EBU R128 supplement s1 for short programmes | `talk.loudness.loudest3s` |
| A stream's frame rate, at most | 60 | YouTube asks for the rate a video was recorded at | `stream.fps.max` |

No platform publishes a loudness target but Spotify. YouTube, TikTok, Instagram and LinkedIn publish none and the vendors' guesses contradict each other.

## The placements

A plan lists one or more in `placements`. `cutroom render` makes a file for each shape they need (the plan's `formats`: `9x16`, `16x9`, `1x1`, `4x5`) and `cutroom package` writes each one's post.

| Placement | Frame | Length | Kept clear | What its post carries | Sound at posting | From |
|---|---|---|---|---|---|---|
| `shorts` | 1080 by 1920 | up to 3 min | as `reels` | a title of up to 100 characters | a sound from the app's own library, added at posting | YouTube's blog of 3 October 2024 and Hydra's `packaging.md`; YouTube publishes no zone |
| `tiktok` | 1080 by 1920 | up to 10 min through its API | as `reels` | a caption whose first line is the title | a sound from the app's own library, added at posting | TikTok's posting guide; it publishes overlay files and no numbers |
| `reels` | 1080 by 1920; the cover's centre 3:4 shows on the grid | 3 s to 15 min; shown to strangers up to 3 min | the top 14 percent, the bottom 35 percent, 6 percent at each side | a caption, five hashtags at most | a sound from the app's own library, added at posting | Meta's Ads Guide for Reels, Instagram's API reference, cutroom's `docs/research/01-commercial-apps-and-editing-craft.md` and Hydra's `packaging.md` |
| `reels-ad` | 1080 by 1920 | TikTok: 21 to 34 s recommended | the same zone | primary text of 44 characters | none added at posting: an ad carries its own bed | Meta's Ads Guide; TikTok's advertising guide |
| `tiktok-ad` | 1080 by 1920 | TikTok: 21 to 34 s recommended | the same zone | primary text of 44 characters | none added at posting: an ad carries its own bed | Meta's Ads Guide; TikTok's advertising guide |
| `linkedin` | 1080 by 1350; 1080 by 1920 where the clip is also made for the feeds | 3 s to 15 min; under 2 min advised | in the tall file, everything that matters inside the centre 4:5, since its vertical feed may crop a tall video at every side | a post whose first 150 characters do the work, which is the length LinkedIn gives for an ad's text | none added at posting | LinkedIn Help, answers a548372, 85306, a6290168 and a424737 |
| `x` | 1920 by 1080 or 1080 by 1080 | 140 s on a free account | the frame's edge | one sentence that stands alone | none added at posting | cutroom's `docs/research/01-commercial-apps-and-editing-craft.md` and Hydra's `packaging.md` |
| `youtube` | 1920 by 1080, or the camera's own size up to 2160 | any; at least three chapters of 10 s or more, the first at 0:00 | the last 20 s, for the end screen | up to three titles and thumbnails for YouTube's own test | none added at posting | YouTube Help, answers 9884579, 6388789 and 13861714 |
| `screen` | 1920 by 1080 | the brief's | the bottom fifth, lost behind heads | nothing | none added at posting | Craft for a screen in a room, where the bottom of the frame is lost behind heads |

Meta's zone is the only one a platform prints, so it serves every upright placement. Where a placement's app adds a sound at posting and the profile burns in no bed, `cutroom package` writes into the post's notes that a trending sound is chosen in the app.

## The files

- One clean file for each format: H.264 at 8 Mbps for upright and square frames and 10 Mbps for 16:9, AAC at 256 kbps and 48 kHz, `+faststart`, no watermark, the captions burned in and `captions.srt` beside it.
- The frame rate is 30, or a stream's own rate up to 60 under `stream`, or the camera's in a full edit.
- The cover is the best-scored face frame of the first 3 s under a profile (the frame at 1 s under `calm`), with the kept cover line set inside the grid's centre 3:4 (`references/titles.md`).

## Length and the loop

- No length is best. YouTube's own Shorts lead asks "To what length do you need to tell your story?" and Instagram's tips of July 2024 say 30 to 60 seconds "see better performance". The profile's band is a starting value and a brief's length wins.
- A loop ending raises a Short's public view count, since every replay is a view. YouTube's engaged views, which its pay rests on, leave loops out. So a loop pays in a campaign that reads the public count and earns nothing from YouTube's own Shorts money. A loop is a slot a variant may test, never a default.

## The post

"Frame the moment, never invent it." A title and a first-frame line are the speaker's own strongest words or the plain fact of what happens, with who it is. What a post's words say is Hydra's craft (`reel-post/references/packaging.md`, mapped in `references/attention.md`). `cutroom titles` checks each line against its placement's `post` row: the sizes are in `references/titles.md`.
