# Choosing the moments

Clip choice is where every tool fails. Independent tests of Opus Clip throw away 13 to 40 percent of its output: cuts mid-sentence, missed punchlines, a joke with no setup, a moment that needs the previous five minutes. In the one controlled study (Rhapsody, 13k podcast episodes, ground truth from YouTube's "Most replayed" data) zero-shot GPT-4o found 26.5 percent of the real highlights. Reading carefully and gating hard beats asking a model for "viral moments".

## Genre first

Decide what the footage is before deciding what counts as evidence.

- **Content in the words** (lecture, talk, interview, podcast, commentary): the moment is what was said. Judge from the transcript; delivery matters second.
- **Reaction-driven** (panel, live stream, audience Q&A): laughter, interruptions and energy spikes point at the moment. Look at `[pause]` gaps and audience words in the transcript and at the frames.
- **Visual-driven** (demo, screen share, whiteboard): the transcript is thin; the moment is what appears. Look at stills (`cutroom stock frame VIDEO SECONDS --out still.jpg`).

## The marks

Where `cutroom marks DIR` has run, `DIR/transcript.marked.txt` is the transcript with each mark at the end of the sentence it falls in: a replay peak of the published video, a loud second, the room reacting, a stream's own clip, a burst of chat. Read it in place of `transcript.transcript.txt`. A mark says where viewers or a room reacted. How much it weighs depends on the genre.

- **Content in the words** (a talk, a lecture, a podcast, an interview): read and gate from the words, as below. A mark then ranks between candidates that read equally well. A mark never makes a candidate on its own: a laugh is worth nothing without its setup inside the clip.
- **A stream, or anything driven by reactions:** the marks come first. Work down them from the strongest. For each, read the sentences around it for a head a stranger can follow and the beat after it for the tail. Open on the reaction itself, as a cold open. A mark with no head a stranger can follow is passed over.
- **Which marks to trust,** most first: the replays of the published video; a stream's own clips and its chat; the room; the loud seconds. A loud second can be a cough, a door or a delivery at the door.
- **A loud mark in a pause** belongs to the sentence before it, since a reaction follows what was said. The marked transcript already puts it there.

## The gate (before any score)

A candidate must hit at least one of these hard. Pleasant, well-spoken and on-topic is not a clip.

1. **An unexpected turn.** A reveal, a contradiction, a pattern nobody saw, the speaker undercutting their own claim.
2. **A strong claim or position** people would argue with or send to someone.
3. **New or useful information** a viewer would save: a number, a mechanism, a result, a broken misconception.
4. **A story with a turn**, told from setup to consequence.
5. **A line that survives being quoted alone.**

Fewer, harder clips. A weak clip costs the account more than a missing one.

## Head and tail (the part that separates this from every clipper)

- **The head is where a stranger can follow.** The first sentence must make sense cold. If it opens on a pronoun with no antecedent ("he", "this", "that one"), an answer to an unheard question, "so anyway", or "as I said", move the start back to where the idea begins, or add one context segment from earlier, or drop the clip.
- **Fix context by moving the start earlier, never by cutting the ending short.** A clip that loses its payoff to gain context has traded down.
- **The tail is after the payoff lands.** Include the beat after it: the laugh, the pause, the "and it kind of makes you think". End on a complete sentence. Never end on a comma, a "but", or a setup for the next thought.
- **Jokes are units.** Setup and punchline together, or neither. A clip where the room laughs but the punchline is missing is never acceptable.
- **Never quote-mine.** The clipped meaning must match what was meant. Stitching two passages is fine only when nothing between them reverses or qualifies the point ("but", "however", "except").
- **The first 3 seconds** must earn the next 3: a claim, a number, a named person, a question, a concrete image. If the strongest line is buried, use a cold open (below) or move the start. Under a profile the opening has rules of its own (The opening, under a profile).

## Cold opens

When the payoff sits after the midpoint, propose a cold open: play the payoff line (3 to 8 s) first, then cut to the setup and let the clip run; the line plays again in full at the end, now earned. Keep the pulled line short, cut it on a word boundary and mark the rejoin with a framing change (the alternating cut zoom does this). This is the strongest hook a talk has and no clipping tool does it automatically.

## The opening, under a profile

A clip's profile (`brief.json`; `cutroom profiles` prints them) sets how it opens. Under the feed profiles (`talk`, `stream`, `ad`, `story`, `promo`) each candidate carries three more fields:

- `opening`: the words that play first, as `{"words": [first, last], "cold": true}` when they play ahead of the passage. Find the strongest second inside the candidate (the reaction, the claim, the number, the line someone would quote) and put it first. Where it sits after the first third of the passage, a cold open is the default. Under `stream` the reaction always opens the clip.
- `layer`: the line on the first frame. It says what the footage does not: who this is, what is at stake, the number. It carries the words a viewer would type to find the clip and never repeats the spoken opening.
- `hookFamily`: the opening's id in Hydra's catalogue of hooks, such as `hook:cold-open` (`references/attention.md` says where the catalogue is and what its ids mean).

`cutroom find` gates the words that play first, beside the warnings it always prints:

| Warning | When | What to do |
|---|---|---|
| `OPEN-SLOW` | the first sentence runs past 4 s or 12 words | open on a shorter line, or later in the sentence |
| `OPEN-FLAT` | the first 3 s of words hold no number, name, question, negation or superlative | look again; code cannot judge a line, so a strong plain line may stay |
| `NO-LAYER` | the `layer` is missing or repeats the spoken opening: four in five of its words are the first 3 s spoken, in order, as `cutroom titles` checks a layer | write a line that adds what the footage lacks |
| `FIRST-FRAME` | the opening's first frame scores under 0.75 for its face: missing, turned away, one eye in view, small or soft | open on a line whose first frame holds a face; where no line has one, choose a layout whose picture does not rest on the face |
| `OPENING` | the edit does not start on the candidate's `opening` | make the first part of `edit` the opening |
| `LENGTH` | the clip runs outside the brief's length (`--min` and `--max`, else `brief.json`) | tighten it or choose another span |

The cut then holds the opening tight: speech starts at once, the pauses of the opening are cut harder than the rest and the first shot frames the face closer. The cover is the best frame of the first seconds for its face.

| What | Number | Rests on | In `cutroom/profiles.py` |
|---|---|---|---|
| The first word has started by | 0.4 s | Hydra's hook rule 2 | `OPENING.firstWord` |
| The head of the first part is searched before its first word no further than | 0.25 s | `DESIGN.md` 4.2 item 1 | `OPENING.headSearch` |
| A cold open is the default where the strongest second sits after this share of the passage | 1/3 | `DESIGN.md` 4.1 item 2 | `OPENING.coldOpenAfter` |
| `OPEN-SLOW`: the first sentence runs past | 4 s or 12 words | `DESIGN.md` 4.1 item 3 | `OPENING.slow` |
| `OPEN-FLAT` reads the words of the first | 3 s | `DESIGN.md` 4.1 item 3 | `OPENING.flatWindow` |
| `FIRST-FRAME`: the first frame's face scores under | 0.75 | `DESIGN.md` 4.3 item 1 | `OPENING.firstFrame` |
| The first shot frames the face, of the crop's width, at up to | 26 percent | `DESIGN.md` 4.3 item 2 | `OPENING.face` |
| without enlarging the source more than | 2 times | `DESIGN.md` 4.3 item 2 | `OPENING.enlargeMax` |
| From the first cut on the face takes, of the crop's width | 17 percent | `DESIGN.md` 4.3 item 2 | `OPENING.faceAfter` |
| The cover is the best-scored face frame of the span | 0 to 3 s | `DESIGN.md` 4.3 item 1 | `OPENING.cover` |
| The clip ends after its last word within | 0.8 s | `DESIGN.md` 4.2 item 3 | `ENDING.afterWord` |

## Scoring and ranking

For each candidate, write one short sentence per axis instead of trusting a number:

| axis | question |
|---|---|
| hook | Would the first 3 seconds stop a stranger scrolling? |
| complete | Head starts a thought, tail finishes it, no missing context? |
| payoff | Is there a turn, a reveal, a punchline or a usable takeaway? |
| density | Does every sentence earn its place, or can it be tightened? |
| audience | Is this new or pointed for these viewers (for an AI-literate audience, basics are not news)? |

**Under `calm`,** a plan that names no profile: score 1 to 5 on each and **rank all candidates against each other**; absolute scores cluster and predict little (Opus's 64-point clip beat its 87-point clip in one test).

**Under a profile,** in this order:

1. **Completeness is a gate.** A candidate whose head a stranger cannot follow or whose tail does not finish its thought is fixed or dropped before anything is ranked.
2. **The opening ranks first.** The candidate whose first three seconds would stop the brief's `viewer` goes first. Payoff, density and audience then break ties, in that order.
3. **A weak opening with nothing stronger inside the candidate to open on is dropped,** however good the rest. A candidate that opens on "So the way this usually works is that the team has been building it for a while" (19 words, nothing in its first three seconds) and holds "Then the money ran out." at 15.8 s opens on that turn or is left out.
4. **A mark breaks a tie** between candidates that read equally well: the stronger mark goes first (The marks, above). Under `stream` the marks set the order and the reading checks each one.

Keep diversity under every profile: no two clips making the same point, telling the same story or landing the same joke.

## Length and format by content

| content | length | format |
|---|---|---|
| one sharp claim, a joke, a one-liner | 15 to 40 s | 9:16 (person is the content) |
| a claim with its argument, a short story | 40 to 90 s | 9:16 and 16:9 |
| a comparison, a list, a montage of people | 90 s to 3 min | both; stage layout |
| an explanation that needs the slides | 1 to 3 min | 16:9 first; 9:16 with stage layout |
| a full section | 5 to 25 min | 16:9, chapter cards |

Each placement's own limits are in `references/audiences.md`. TikTok's Creator Rewards pay only on clips of 60 s or more. Keep 9:16 clips under 3 minutes unless the person says otherwise.

## Directed requests

When the user names a moment ("the part where I compare the CEOs"), search the transcript for the names and terms, read two minutes either side and build that clip first. Offer a short cut (the sharpest 45 to 60 s) alongside the full passage when the passage runs past 2 minutes.

## Tightening inside a clip

- Cut restarts, false starts, stumbles, "um/uh" and "like" when it is filler; keep "like" when it is part of the rhythm and cutting it would leave a stub.
- `cutroom plan` cuts every pause longer than the profile's budget (`references/joins.md`; `--max-pause` sets another). Keep the pause before a punchline or after a dry line (`"keepPauses": true` on that part): for this kind of speaker the pause is often the joke. `keepPauses` and `holds` win over the budget.
- A cut that changes a number, a negation or a qualifier is a meaning change. Do not make it.
- Every internal cut becomes a jump cut, which the camera covers with a change of framing so it reads as a second camera (`references/joins.md`). Keep internal cuts to what the clip needs: one every 3 to 6 seconds is the ceiling for a talk. Under a profile the pace rule in `cutroom plan` adds a punch-in wherever the picture would hold still longer than the profile allows and marks it `"auto": true`.

## candidates.json

```json
[
  {
    "id": "c01",
    "title": "Seven AI leaders, one uncomfortable pattern",
    "edit": [{"words": [5764, 5782]}, {"words": [5072, 5098]}],
    "opening": {"words": [5764, 5782], "cold": true},
    "layer": "Seven AI leaders,\none uncomfortable pattern",
    "hookFamily": "hook:cold-open",
    "hook": "the uncomfortable pattern is that the optimist camps are the CEOs whose companies are valued at billions",
    "payoff": "the concern camp are researchers with no equity stake",
    "standalone": "names every person it discusses; the pattern line needs no earlier context",
    "format": ["9x16", "16x9"],
    "preset": "lecture",
    "graphics": "stance board: each leader lands on a speed-up / slow-down axis; reveal regroups by who holds equity",
    "scores": {"hook": 5, "complete": 5, "payoff": 5, "density": 4, "audience": 5},
    "flags": ["commentary on named public figures"]
  }
]
```

`cutroom find` resolves each `edit`, prints its exact first and last sentences and duration and flags weak openers, comma endings, dangling references, doubtful words and platform-length problems. Under a profile it also prints each opening with its first frame's score and gates it (The opening, under a profile). `opening`, `layer` and `hookFamily` are read under a profile only. Read its output before presenting anything.

## Presenting picks

AskUserQuestion, multiSelect, up to four options per question. Label: `Title (1:24)`. Description: the hook line in quotes and one clause on why it works. Put the recommended ones first and say so. If there are more than four strong picks, ask twice (top four, then the next four), or say "I'll also cut these three unless you say no".

## Optional: audience data

If the talk is already on YouTube, `cutroom ingest SOURCE --project DIR --youtube URL` pulls the "Most replayed" graph: its peaks are real viewers' behaviour and a better prior than any rubric. `cutroom marks` lays them beside the transcript (The marks, above). After posting, each exported clip's `row.json` holds the fields its numbers come back into; read them before the next selection of the same account.
