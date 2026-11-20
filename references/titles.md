# Titles and the lines on screen

Three kinds of line pass through one verb, `cutroom titles`: the layer on the first frame, the post's title for each placement and the line set on the cover. A lecture's opening title and its chapter titles are the edit job's overlays (`references/longform.md`).

## What is known

- **Nobody can pick the winner ahead.** Upworthy ran 32,487 tests of headlines for the same story. Given a pair, the best model named the winner 54.4 percent of the time (Gligorić and others, PLOS ONE, 2023). So three titles go out and viewers choose.
- **A few small pulls hold up,** each one or two percent, on news headlines of a decade ago. Each negative word raised clicks by 2.3 percent and each positive one lowered them by 1.0 (Robertson and others, Nature Human Behaviour, 2023). Numbers, concrete words, one person at the centre and a forward reference that the story then resolves raised clicks. Speaking to the reader and promising to teach lowered them (Banerjee and Urminsky, read in its 2021 draft). In 7,371 tests at the Washington Post the simpler headline almost always won (Shulman and others, Science Advances, 2024).
- **YouTube's own advice:** "put the most important words near the beginning", "be accurate", "be succinct", since "viewers may only see part of your title". Its Test & compare takes up to three titles and thumbnails for one video and picks the winner by its share of watch time. It does not run on Shorts.
- **A promise the video does not keep is punished everywhere.** YouTube removes titles with "promises or claims that aren't delivered within the video itself". Meta lowers posts that withhold information or use "sensationalist phrasing", whole words in capitals and lines such as "You won't believe". It also lowers posts that ask for likes or comments.
- **Nothing measured** says how many words a first frame can carry. One vendor's count of 11,223 thumbnails found text on 77 percent with a median of four words.

## The layer

The layer is what the poster adds to footage: one line on the first frame that says what the footage does not. Who this is, what is at stake, the number. It carries the words a viewer would type to find the video and never repeats the spoken opening. Instagram, TikTok and YouTube each stop showing an account to strangers when most of what it posts is someone else's work with nothing added. A line that adds context is one of the additions each names, while subtitles, a border or a credit are not (Hydra's `reel-post/references/packaging.md`, mapped in `references/attention.md`).

Under every profile but `calm` the layer is drawn as the sticker: centred under the top 14 percent of the frame in the upper third, black words on a white box or white on black (`layer.treatment`), two lines at most, drawn in full on frame 0. It matches Hydra's `caption:native-sticker`, so a clip posted through an API and one typed in the app read alike. Under `calm` the layer is the paper card in the top left.

```json
"layer": {"text": "Why most startups die\nin their second year", "hold": 3, "disclosure": "Paid partnership"}
```

`hold` is seconds from the first frame or `"all"` (the profile's own where the plan writes none: 3 s, or the whole clip under `stream`). `disclosure` puts the brief's words at the start of the first frame for a paid clip; a campaign rejects a paid clip without them. `hook` is read as the layer's other name.

## How it works

1. **The session writes `DIR/clips/ID/titles.json`:** about twelve candidates across six families (`claim`, `number`, `stake`, `contrast`, `name`, `question`: the question the video answers). Each has its `text`, its `family`, where it `goes` (`layer`, `title` or `cover`), the words a viewer would type to find it (`search`) and `pays`: the word range of the edit that delivers what the line promises, as `[first, last]` word indices of the transcript. Write them the way the profile's viewer talks: a loose spoken sentence for `stream` and `ad`, the speaker's own words for `talk`.

   ```json
   {"candidates": [
     {"id": "t01", "family": "claim", "goes": "title", "text": "Why most startups die in their second year",
      "search": ["startups second year"], "pays": [120, 134]}]}
   ```

2. **`cutroom titles DIR/clips/ID --real real-titles.txt`** checks each one and says why a line fails, in `titles.check.json`:
   - **Paid.** Every word of `pays` plays in the edit, but for a word the plan's `cut` takes out, which may sit inside the range as long as the line quotes none of the cut words (three of the line's words in a row said only by cut words fail); a number in the line is said in the words of the range that play and a name is spelt as the captions spell it. This one check keeps a strong title inside every platform's rule.
   - **Front-loaded.** The `search` words end within the first characters a viewer sees.
   - **Sized.** A title fits each of the plan's placements; a layer fits two lines of the sticker inside the band; a cover holds four words.
   - **Adds.** A layer whose words are the first seconds spoken, in order, adds nothing and fails.
   - **Plain.** No word in capitals unless the recording spells it so (an acronym such as AI), one exclamation mark at most, none of the phrases Meta names, no request for a like or a comment.

   With `--real`, a file of real titles from the placement (one a line, or a `.tsv`'s first column), it writes the reader's folder `titles.read/` with two files: `viewer.txt` holds the brief's `viewer` sentence and `lines.txt` the passing candidates mixed among the real titles, numbered. The key to which line is which is `titles.key.json`, outside the folder.
3. **A fresh session reads them as the viewer.** Give it the `titles.read/` folder and nothing else. It names the lines it would tap, in its order. One round.
4. **Three are kept.** `cutroom titles DIR/clips/ID --keep 7,2,11` takes its picks by their numbers in `lines.txt` (or by candidate ids), passes over the real titles and keeps the first three candidates. Where the picks hold fewer than three candidates, it fills the rest with the next passing candidates in `titles.json`'s order and says so. The first is the default: it writes the plan's `titles` (the post's `title`, the default's `family`, the `cover` line and the three `kept`) and, where it goes to the layer, `layer.text`. The other two become children in the `layer` or `title` slot (`cutroom variants DIR/clips/ID --kept`). On `youtube` all three go into Test & compare, each with its own cover.
5. **The rows bring the answer back.** Each exported clip's `row.json` names its title's family. The family that wins for an account is written first the next time.

The cover is the best-scored face frame of the opening's first 3 s with the kept cover line set large inside the grid's centre 3:4. `cutroom package` draws it.

## The numbers

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The `search` words end within, in characters | 40 | YouTube: "put the most important words near the beginning" | `TITLES.front` |
| A layer holds at most, in words | 10 | `DESIGN.md` 4.4 | `TITLES.layerWords` |
| on lines of the sticker, at most | 2 | `DESIGN.md` 4.3 item 3 | `TITLES.layerLines` |
| The sticker's type on a 1,080-wide frame | 72 to 88 px | `DESIGN.md` 4.3 item 3 | `STICKER.size` |
| A cover holds at most, in words | 4 | one vendor's median of 11,223 thumbnails | `TITLES.coverWords` |
| The cover line's type, the largest that fits two lines | 96 to 160 px | a starting value | `TITLES.coverPx` |
| A layer fails Adds when its words are the spoken opening of the first | 3 s | `DESIGN.md` 4.1 item 3 | `TITLES.opening` |
| in order, for a share of its words of | 80 percent | four words in five | `TITLES.repeat` |
| Exclamation marks in a line, at most | 1 | Meta's rules on sensational phrasing | `TITLES.exclamations` |
| Lines kept after the viewer's read | 3 | YouTube's Test & compare takes three | `TITLES.keep` |
| Real titles in the reader's folder for each candidate | 2 | `DESIGN-2.md` 6.2 step 3 | `TITLES.among` |
| A Shorts title, in characters | 100 | YouTube's blog of 3 October 2024 | `PLACEMENTS.shorts.post.title` |
| with what matters within, in characters | 50 | "viewers may only see part of your title" | `PLACEMENTS.shorts.post.front` |
| Meta's primary text for an ad, in characters | 44 | Meta's Ads Guide | `PLACEMENTS.reels-ad.post.primaryText` |
| The opening of a LinkedIn post that does the work, in characters | 150 | LinkedIn Help | `PLACEMENTS.linkedin.post.first` |
| Hashtags on Reels, at most | 5 | Instagram, December 2025 | `PLACEMENTS.reels.post.hashtags` |
| Titles for YouTube's Test & compare | 3 | YouTube Help, answer 13861714 | `PLACEMENTS.youtube.post.titles` |

What a post's words say beyond these checks (the caption's first line, its hashtags, where the link goes, the disclosure) is Hydra's (`references/attention.md`). `cutroom package` writes `post.md` for each clip from the kept titles, with a pointer to those rules.
