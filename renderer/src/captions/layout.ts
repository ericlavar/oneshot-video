import { measureText } from "@remotion/layout-utils";
import { FONT } from "../theme";
import type { Preset } from "./presets";

// A caption token in EDIT seconds (render.py maps source time to edit time).
export type Token = {
  text: string;
  start: number;
  end: number;
  emph?: "accent" | "serif";
  speaker?: string; // "A" | "B" for LEDGER
  breakAfter?: boolean; // force a page break after this word (planner's choice)
};

export type LaidWord = {
  text: string;
  start: number;
  end: number;
  emph?: "accent" | "serif";
  x: number; // left edge inside the block
  line: number;
  width: number;
  fontSize: number;
  family: string;
  italic: boolean;
  weight: number;
};

export type Page = {
  start: number; // first word start (seconds, edit time)
  end: number; // last word end
  showFrom: number; // with lead
  showTo: number; // with hold, clipped by the next page
  words: LaidWord[];
  lineWidths: number[];
  width: number;
  height: number;
  lineHeightPx: number;
  speaker?: string;
  preset: Preset; // the preset that draws the page: the clip's, or the opening's (layoutPages)
  wordPage?: boolean; // timed as a word page whatever the row: the opening's, where its preset lays word pages
};

// Caption timing under a profile (cutroom/profiles.py `captionTiming`, mirrored in cutroom/captions.py time_pages):
// render.py hands it in with the clip's frame rate and the edit seconds of its cuts. Without it pages keep the
// preset's own lead and hold.
export type Timing = {
  lead: number; // s a page arrives before its first word, at most (the preset's own lead where shorter)...
  lateFrames: number; // ...and the frames it may arrive after it
  hold: number; // s it stays past its last word when nothing follows
  word: number; // s a page of one word stays at least
  page: number; // s a page of several words stays at least
  max: number; // s a page stays at most
  cps: number; // characters a second it can be read at, spaces counted
  speech: boolean; // word pages: a page whose words are said faster than `cps` is read in time when it shows for as
  // long as they take to say, from its first word's start to its last word's end
  cut: number; // s: a page that would end this close to a cut ends on it
  contrast: number;
  fps: number;
  cuts: number[]; // edit seconds
};

const CLAUSE_OPENERS = new Set([
  "but", "so", "and", "because", "which", "that", "then", "when", "while", "if", "or", "although", "however",
]);

const cased = (t: string, mode: Preset["textCase"], first: boolean) => {
  if (mode === "lower") return t.toLowerCase();
  if (mode === "sentence" && first) return t.charAt(0).toUpperCase() + t.slice(1);
  return t;
};

// Group tokens into pages on breath and clause, never on a fixed word count alone.
export const groupPages = (tokens: Token[], p: Preset): Token[][] => {
  const pages: Token[][] = [];
  let cur: Token[] = [];
  let chars = 0;
  const flush = () => {
    if (cur.length) pages.push(cur);
    cur = [];
    chars = 0;
  };
  tokens.forEach((t, i) => {
    const prev = tokens[i - 1];
    const gapMs = prev ? (t.start - prev.end) * 1000 : 0;
    const bare = t.text.replace(/[^\p{L}\p{N}']/gu, "").toLowerCase();
    if (cur.length) {
      const dur = (t.end - cur[0].start) * 1000;
      const prevEndsSentence = /[.!?]["')\]]?$/.test(prev.text);
      const prevEndsClause = /[,;:]$/.test(prev.text);
      const tooLong = cur.length >= p.chunk.maxWords || chars + t.text.length + 1 > p.chunk.maxChars * p.chunk.maxLines;
      const speakerChange = t.speaker !== undefined && t.speaker !== prev.speaker;
      if (
        prev.breakAfter ||
        speakerChange ||
        gapMs >= p.chunk.breakOnSilenceMs ||
        prevEndsSentence ||
        tooLong ||
        (dur > p.chunk.combineMs && (prevEndsClause || CLAUSE_OPENERS.has(bare))) ||
        dur > p.chunk.combineMs * 1.8
      ) {
        flush();
      }
    }
    cur.push(t);
    chars += t.text.length + 1;
  });
  flush();
  // No orphan one-word pages glued to a longer thought, unless the preset is word-by-word or the planner broke there.
  if (p.chunk.maxWords > 2) {
    for (let i = pages.length - 1; i > 0; i--) {
      const pg = pages[i];
      const before = pages[i - 1];
      const gap = pg[0].start - before[before.length - 1].end;
      const endsSentence = /[.!?]["')\]]?$/.test(before[before.length - 1].text);
      if (pg.length === 1 && gap < 0.25 && !endsSentence && before.length < p.chunk.maxWords + 1 &&
          pg[0].speaker === before[0].speaker && !before[before.length - 1].breakAfter) {
        before.push(...pg);
        pages.splice(i, 1);
      }
    }
  }
  return pages;
};

// The frames a page may show on under a profile's timing (cutroom/captions.py Clock): from `lead` before its first
// word, never before the clip's first frame, to `lateFrames` after it; for `word` or `page` at least and long enough
// to be read at `cps`, or under `speech` as long as its words take to say where that is shorter. arrive() gives a
// page's first frame: on a cut inside its window where it keeps `need` frames before `lateNext` (the latest the next
// page may arrive, null for the last page), else its earliest; after the page before it and later where that page
// needs the time, as far as this page's own window allows. lay() lays pages in order: [first frame, need] of each,
// from [first word's start, chars, words, last word's end, the lead of the page's own preset in ms where it names one,
// whether it is a word page whatever the row].
type Laid = [number, number];
const clock = (T: Timing, leadMs: number) => {
  const fps = T.fps;
  const cuts = T.cuts.map((c) => Math.floor(c * fps + 0.5));
  const early = (start: number, ms = leadMs) => Math.max(Math.ceil((start - Math.min(ms / 1000, T.lead)) * fps - 1e-6), 0);
  const late = (start: number) => Math.floor(start * fps + 1e-6) + T.lateFrames;
  const need = (chars: number, words: number, said: number, word = false) => {
    const read = T.speech || word ? Math.min(chars / T.cps, said) : chars / T.cps;
    return Math.ceil(Math.max(words === 1 || word ? T.word : T.page, read) * fps - 1e-6);
  };
  const arrive = (start: number, n: number, lateNext: number | null, before: Laid | null, ms = leadMs) => {
    const e = early(start, ms);
    const l = late(start);
    let a = cuts.find((c) => e <= c && c <= l && (lateNext === null || lateNext - c >= n)) ?? e;
    if (before) a = Math.max(a, before[0] + 1, Math.min(before[1], l));
    return a;
  };
  const lay = (pages: [number, number, number, number, number?, boolean?][]): Laid[] => {
    const out: Laid[] = [];
    pages.forEach(([start, chars, words, end, ms, word], k) => {
      const n = need(chars, words, end - start, word);
      const lateNext = k + 1 < pages.length ? late(pages[k + 1][0]) : null;
      const prev = out.length ? out[out.length - 1] : null;
      out.push([arrive(start, n, lateNext, prev ? [prev[0], prev[0] + prev[1]] : null, ms), n]);
    });
    return out;
  };
  return { fps, cuts, late, need, arrive, lay };
};

const SENTENCE_END = /[.!?]["')\]]?$/;
const bare = (text: string) => text.replace(/[^\p{L}\p{N}']/gu, "").toLowerCase();

// The preset's pages, with the words of those that would be read too fast or shown too briefly given again
// (cutroom/captions.py balance()). A page falls short by the frames its need runs past the next page's arrival, the
// pages laid in order as timePages() lays them. Around each page that falls short, the words of it and the page each
// side of it are split into pages again: the split that falls short by the fewest frames, then breaks off a clause the
// fewest times, then keeps the most of the preset's own breaks, then has the fewest pages, then the earliest breaks.
// Each page of a split fits the preset's lines (`maxChars` times `maxLines`) and holds at most `maxWords` words or one
// whole sentence, one speaker and no break the plan wrote inside it. A split is taken where none of its pages, nor the
// page before it, falls short and the pages in all fall short by fewer frames.
export const balancePages = (groups: Token[][], p: Preset, T: Timing): Token[][] => {
  const C = clock(T, p.leadMs);
  const room = p.chunk.maxChars * p.chunk.maxLines;
  const most = p.chunk.maxWords;
  const chars = (g: Token[]) => g.reduce((s, t) => s + t.text.length, 0) + g.length - 1;
  const fits = (g: Token[], before: Token | null) => {
    const whole = (before === null || SENTENCE_END.test(before.text)) && SENTENCE_END.test(g[g.length - 1].text);
    return (g.length <= most || whole) && g.every((t) => t.speaker === g[0].speaker) && !g.slice(0, -1).some((t) => t.breakAfter);
  };
  const onClause = (t: Token, u: Token) => SENTENCE_END.test(t.text) || /[,;:]$/.test(t.text) || CLAUSE_OPENERS.has(bare(u.text));
  const lay = (gs: Token[][]) =>
    C.lay(gs.map((g) => [g[0].start, chars(g), g.length, g[g.length - 1].end] as [number, number, number, number]));
  const shorts = (gs: Token[][]) => {
    const laid = lay(gs);
    return laid.map((x, k) => (k + 1 < laid.length ? Math.max(0, x[0] + x[1] - laid[k + 1][0]) : 0));
  };
  const sum = (xs: number[]) => xs.reduce((s, x) => s + x, 0);
  type Key = [number, number, number, number, number[]];
  const less = (x: Key, y: Key) => {
    for (let i = 0; i < 4; i++) if (x[i] !== y[i]) return (x[i] as number) < (y[i] as number);
    for (let i = 0; i < Math.min(x[4].length, y[4].length); i++) if (x[4][i] !== y[4][i]) return x[4][i] < y[4][i];
    return x[4].length < y[4].length;
  };
  // [frames short, pages] of the best split of `tokens`, laid after the page `prior` (its first frame and the frame its
  // need runs to, or null) and before a page whose latest arrival is `lateAfter` (null at the end).
  const split = (tokens: Token[], before: Token | null, prior: Laid | null, lateAfter: number | null, breaks: Set<number>) => {
    const m = tokens.length;
    // At each token: the key of the best split up to it, by the first frame and the need's end of the page before it.
    const best: Map<string, { state: Laid | null; key: Key }>[] = Array.from({ length: m + 1 }, () => new Map());
    best[0].set(prior ? `${prior[0]},${prior[1]}` : "-", { state: prior, key: [0, 0, 0, 0, []] });
    for (let j = 0; j < m; j++) {
      for (const { state, key } of best[j].values()) {
        for (let i = j + 1; i <= m; i++) {
          const g = tokens.slice(j, i);
          if (chars(g) > room) break;
          if (!fits(g, j ? tokens[j - 1] : before)) continue;
          const n = C.need(chars(g), g.length, g[g.length - 1].end - g[0].start);
          const lateNext = i < m ? C.late(tokens[i].start) : lateAfter;
          const a = C.arrive(g[0].start, n, lateNext, state);
          let short = state ? Math.max(0, state[1] - a) : 0;
          if (i === m && lateAfter !== null) short += Math.max(0, a + n - lateAfter);
          const cand: Key = [key[0] + short, key[1] + (i < m && !onClause(tokens[i - 1], tokens[i]) ? 1 : 0),
            key[2] - (breaks.has(i) ? 1 : 0), key[3] + 1, [...key[4], i]];
          const id = `${a},${a + n}`;
          const cur = best[i].get(id);
          if (!cur || less(cand, cur.key)) best[i].set(id, { state: [a, a + n], key: cand });
        }
      }
    }
    let top: Key | null = null;
    for (const { key } of best[m].values()) if (!top || less(key, top)) top = key;
    if (!top) return null;
    const out: Token[][] = [];
    let a = 0;
    for (const b of top[4]) {
      out.push(tokens.slice(a, b));
      a = b;
    }
    return [top[0], out] as [number, Token[][]];
  };
  let gs = groups.map((g) => [...g]);
  for (;;) {
    const now = shorts(gs);
    let changed = false;
    for (let k = 0; k < gs.length && !changed; k++) {
      if (!now[k]) continue;
      const a = Math.max(k - 1, 0);
      const b = Math.min(k + 1, gs.length - 1);
      const laid = lay(gs);
      const prior: Laid | null = a ? [laid[a - 1][0], laid[a - 1][0] + laid[a - 1][1]] : null;
      const lateAfter = b + 1 < gs.length ? C.late(gs[b + 1][0].start) : null;
      const window: Token[] = [];
      const breaks = new Set<number>();
      gs.slice(a, b + 1).forEach((g) => {
        window.push(...g);
        breaks.add(window.length);
      });
      const found = split(window, a ? gs[a - 1][gs[a - 1].length - 1] : null, prior, lateAfter, breaks);
      if (!found || found[0]) continue;
      const fresh = [...gs.slice(0, a), ...found[1], ...gs.slice(b + 1)];
      if (sum(shorts(fresh)) < sum(now)) {
        gs = fresh;
        changed = true;
      }
    }
    if (!changed) return gs;
  }
};

const measure = (text: string, family: string, size: number, weight: number, italic: boolean, trackingEm: number) =>
  measureText({
    text,
    fontFamily: family,
    fontSize: size,
    fontWeight: weight,
    letterSpacing: `${trackingEm}em`,
    additionalStyles: italic ? { fontStyle: "italic" } : undefined,
    validateFontIsLoaded: false,
  }).width;

// When each page shows under a profile, in whole frames: from `lead` before its first word (on a cut inside that
// window where the page keeps the time it needs, never later than `lateFrames` after the word, never before the
// clip's first frame) until `hold` past its last word or the next page's arrival; at least `word` or `page` and long
// enough to read at `cps`, the next page arriving later within its own window where it must; on a cut within `cut` of
// its end where its words are said; `max` at most. Each page shows on the frames from its first up to its end;
// showFrom and showTo sit a hundredth of a frame before them. A page arrives by the lead of the preset that draws it;
// `leadMs` stands for it where a page names none. A word page whatever the row stays at least a lone word's time.
export const timePages = (pages: Page[], T: Timing, leadMs: number): Page[] => {
  const C = clock(T, leadMs);
  const fps = T.fps;
  const reach = T.cut * fps;
  const laid = C.lay(pages.map((p) => [p.start, p.words.reduce((s, w) => s + w.text.length, 0) + p.words.length - 1, p.words.length, p.end,
    p.preset?.leadMs, p.wordPage]));
  return pages.map((p, k) => {
    const [a, need] = laid[k];
    const nxt = k + 1 < pages.length ? laid[k + 1][0] : undefined;
    const said = Math.ceil(p.end * fps - 1e-6);
    // Half a second past its last word, or as long as it needs, as far as the next page's arrival.
    let end = Math.max(Math.ceil((p.end + T.hold) * fps - 1e-6), a + need);
    if (nxt !== undefined) end = Math.min(end, nxt);
    const from = end;
    const near = C.cuts.filter((c) => Math.abs(c - from) <= reach && c !== from && c >= said && c - a >= need && (nxt === undefined || c <= nxt));
    if (near.length) {
      end = near.reduce((b, c) => (Math.abs(c - from) < Math.abs(b - from) || (Math.abs(c - from) === Math.abs(b - from) && c < b) ? c : b));
    }
    end = Math.max(Math.min(end, a + Math.floor(T.max * fps + 0.5)), a);
    return { ...p, showFrom: (a - 0.01) / fps, showTo: (end - 0.01) / fps };
  });
};

// The words of each page with the preset that draws it and whether it is a word page whatever the row
// (cutroom/captions.py page_groups()): the clip's preset `p`, or the opening's where one is given (DESIGN.md 4.3 item 5).
// Each preset groups its words (groupPages) and, under a timing, gives them again (balancePages). The opening's preset
// lays its pages over all the words, as word pages where it has `wordPages` (a lone word's time at least, or as long as
// their words take to say); those whose first word starts before `until` are drawn in it and `p` lays the words after
// them, so the switch falls between two pages.
export type Opening = { p: Preset; until: number; wordPages?: boolean };
type Group = [Token[], Preset, boolean];
export const pageGroups = (tokens: Token[], p: Preset, timing?: Timing | null, opening?: Opening | null): Group[] => {
  const lay = (toks: Token[], q: Preset, T?: Timing | null) => (T ? balancePages(groupPages(toks, q), q, T) : groupPages(toks, q));
  const word = !!(opening?.wordPages && timing);
  const own = word && timing ? { ...timing, page: timing.word, speech: true } : timing;
  const head = opening ? lay(tokens, opening.p, own).filter((g) => g[0].start < opening.until) : [];
  const used = head.reduce((s, g) => s + g.length, 0);
  return [
    ...head.map((g): Group => [g, opening!.p, word]),
    ...lay(tokens.slice(used), p, timing).map((g): Group => [g, p, false]),
  ];
};

export const layoutPages = (
  tokens: Token[],
  p: Preset,
  vertical: boolean,
  maxWidth: number,
  sentenceStartIdx: Set<number>,
  timing?: Timing | null,
  opening?: Opening | null,
): Page[] => {
  const groups = pageGroups(tokens, p, timing, opening);
  const tokenIndex = new Map(tokens.map((t, i) => [t, i]));
  // Each preset's type, measured once.
  const metrics = (q: Preset) => {
    const size = vertical ? q.size.v : q.size.h;
    const baseFamily = q.family === "serif" ? FONT.serif : FONT.sans;
    const baseItalic = !!q.italic;
    // A lone space measures short once tracking is negative; use the gap inside a word pair.
    const spaceW = Math.max(
      measure("a a", baseFamily, size, q.weight, baseItalic, q.tracking) - measure("aa", baseFamily, size, q.weight, baseItalic, q.tracking),
      size * 0.26,
    );
    const charW = size * (q.family === "serif" ? 0.36 : q.weight >= 700 ? 0.5 : 0.47);
    return { size, baseFamily, baseItalic, lineHeightPx: Math.round(size * q.lineHeight), spaceW,
      measureCap: Math.min(maxWidth, q.chunk.maxChars * charW) };
  };
  const measured = new Map<Preset, ReturnType<typeof metrics>>();

  const pages: Page[] = groups.map(([g, q, word]) => {
    if (!measured.has(q)) measured.set(q, metrics(q));
    const { size, baseFamily, baseItalic, lineHeightPx, spaceW, measureCap } = measured.get(q)!;
    const words = g.map((t) => {
      const idx = tokenIndex.get(t)!;
      const serif = t.emph === "serif" && q.emphasis !== "none";
      const family = serif ? FONT.serif : baseFamily;
      const italic = serif ? true : baseItalic;
      const weight = serif ? 400 : q.weight;
      const fontSize = serif ? Math.round(size * q.emphasisScale) : size;
      const text = cased(t.text, q.textCase, sentenceStartIdx.has(idx));
      // Reserve the width of the heaviest state so nothing reflows when a word lights up.
      const width = measure(text, family, fontSize, weight, italic, serif ? 0 : q.tracking);
      return { t, text, family, italic, weight, fontSize, width };
    });

    // Line breaking: one line if it fits, else the most balanced split (no one-word orphan).
    const total = words.reduce((s, w) => s + w.width, 0) + spaceW * (words.length - 1);
    let breaks: number[] = [];
    if (total > measureCap && words.length > 1) {
      if (q.chunk.maxLines >= 2) {
        let best = -1;
        let bestScore = Infinity;
        for (let k = 1; k < words.length; k++) {
          const w1 = words.slice(0, k).reduce((s, w) => s + w.width, 0) + spaceW * (k - 1);
          const w2 = words.slice(k).reduce((s, w) => s + w.width, 0) + spaceW * (words.length - k - 1);
          const over = Math.max(0, w1 - maxWidth) + Math.max(0, w2 - maxWidth);
          // Prefer breaking after punctuation or before a clause opener.
          const bonus = /[,;:]$/.test(words[k - 1].text) || CLAUSE_OPENERS.has(words[k].text.toLowerCase()) ? 0.85 : 1;
          const orphan = k === 1 || k === words.length - 1 ? 1.4 : 1;
          const score = (Math.max(w1, w2) + over * 10) * bonus * orphan;
          if (score < bestScore) {
            bestScore = score;
            best = k;
          }
        }
        breaks = [best];
        // Three-line presets: greedy for anything still too wide.
        if (q.chunk.maxLines >= 3) {
          const w2 = words.slice(best).reduce((s, w) => s + w.width, 0) + spaceW * (words.length - best - 1);
          if (w2 > maxWidth) {
            let acc = 0;
            for (let k = best; k < words.length; k++) {
              acc += words[k].width + (k > best ? spaceW : 0);
              if (acc > maxWidth * 0.95 && k > best) {
                breaks.push(k);
                break;
              }
            }
          }
        }
      }
    }

    const laid: LaidWord[] = [];
    const lineWidths: number[] = [];
    let line = 0;
    let x = 0;
    words.forEach((w, i) => {
      if (breaks.includes(i)) {
        lineWidths.push(x - spaceW);
        line += 1;
        x = 0;
      }
      laid.push({
        text: w.text,
        start: w.t.start,
        end: w.t.end,
        emph: q.emphasis === "none" ? undefined : w.t.emph,
        x,
        line,
        width: w.width,
        fontSize: w.fontSize,
        family: w.family,
        italic: w.italic,
        weight: w.weight,
      });
      x += w.width + spaceW;
    });
    lineWidths.push(x - spaceW);
    const width = Math.max(...lineWidths);
    return {
      start: g[0].start,
      end: g[g.length - 1].end,
      showFrom: g[0].start - q.leadMs / 1000,
      showTo: g[g.length - 1].end + q.holdMs / 1000,
      words: laid,
      lineWidths,
      width,
      height: lineHeightPx * lineWidths.length,
      lineHeightPx,
      speaker: g[0].speaker,
      preset: q,
      wordPage: word,
    };
  });

  if (timing) return timePages(pages, timing, p.leadMs);
  // Pages never overlap; a page yields 2 frames (at 30 fps) before the next one leads in.
  for (let i = 0; i < pages.length - 1; i++) {
    const next = pages[i + 1];
    const q = pages[i].preset;
    pages[i].showTo = Math.min(pages[i].showTo, next.showFrom - 0.001);
    pages[i].showTo = Math.max(pages[i].showTo, Math.min(pages[i].showFrom + 0.5, next.showFrom - 0.001));
    if (q.clearOnPauseMs && next.start - pages[i].end > q.clearOnPauseMs / 1000) {
      pages[i].showTo = Math.min(pages[i].showTo, pages[i].end + 0.5);
    }
  }
  return pages;
};
