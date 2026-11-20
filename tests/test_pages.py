"""The pages a session reads, held to the code (DESIGN-2.md 3.8 rule 1; build/plan.md row 19).

1. The numbers. `references/audiences.md` holds the profiles table of DESIGN-2.md 4.2, the placements table of 4.3
   and where each profile's values come from, word for word as cutroom/profiles.py holds them. Every other number a
   page takes from that table sits in a table of its own with a column headed "In `cutroom/profiles.py`", which
   names where the table keeps it: `talk.pauses.first8` is the `first8` of the `pauses` row of `talk` (or of the
   profile it starts from) and `JOINS.crossfade` is the `crossfade` of the constant JOINS. The row's "Number" cell
   says that value: the same numbers in the same order, where "percent" reads a share as hundredths, "ms" reads
   seconds as thousandths (a key that ends in `Ms` holds milliseconds already) and "1/7" is a seventh. A value
   that is a name stands in the cell in backticks.
2. The verbs and the links. Every `cutroom VERB` a page names in code is a verb of cutroom/cli.py. Every page a
   page links to exists, as does every cutroom page it names in code (the research reports in docs/research quote
   other repositories' paths, so only their links are read). No page runs a script or a module itself: a verb runs
   each.
3. Hydra's paths. Every Hydra page `references/attention.md` names exists in Hydra's repository and every Hydra
   id it names stands in one of them. Skipped where that repository is not on this Mac, since the public has no
   Hydra.

The checks are functions of the pages' text and of a profiles module, so a test can hand them a changed copy of
either and see them fail.
"""
import math
import os
import re
import types
import unittest
from pathlib import Path

from cutroom import profiles as P
from cutroom.cli import TABLE

ROOT = Path(__file__).resolve().parent.parent
KEY_COLUMN = "In `cutroom/profiles.py`"
NUMBER_COLUMN = "Number"
# cutroom's own top folders: a path that starts with one is cutroom's, any other `a/b.md` in attention.md is Hydra's.
OWN = {"references", "workflows", "edit", "docs", "build", "cutroom", "renderer", "tests", "examples",
       "cli", "assets", "work"}
PLACEMENT_HEAD = ["Placement", *(h for _, h in P.PLACEMENT_ROWS)]


def pages(root=ROOT):
    """Every page a session or a reader of the repository reads, by its path from the top: text."""
    found = [root / n for n in ("SKILL.md", "README.md", "AGENTS.md") if (root / n).is_file()]
    found += [root / "edit" / "SKILL.md"]
    for folder in ("workflows", "references", "docs/research"):
        found += sorted((root / folder).glob("*.md"))
    return {str(p.relative_to(root)): p.read_text() for p in found if p.is_file()}


def tables(text):
    """Each markdown table of a page as its rows of cells, the header first, the separator left out."""
    out, rows = [], []
    for line in text.splitlines() + [""]:
        if line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                rows.append(cells)
        elif rows:
            out.append(rows)
            rows = []
    return out


NUMBER = re.compile(r"(?<![\w.,/])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:/\d+)?")


def said(cell):
    """The numbers a cell says, in order."""
    out = []
    for n in NUMBER.findall(cell):
        n = n.replace(",", "")
        top, _, bottom = n.partition("/")
        out.append(float(top) / float(bottom) if bottom else float(top))
    return out


def lookup(key, table):
    """The value a key names in the profiles module `table`; KeyError with the reason where it names none."""
    head, *rest = key.split(".")
    if head in table.PROFILES:
        if not rest:
            raise KeyError(f"`{key}` names a profile and no row")
        v = table.value(head, rest.pop(0))
    elif hasattr(table, head):
        v = getattr(table, head)
    else:
        raise KeyError(f"`{head}` is neither a profile nor a table of cutroom/profiles.py")
    for k in rest:
        if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], str):
            v = v[1]  # a row: its words and its value
        if not isinstance(v, dict) or k not in v:
            raise KeyError(f"`{key}`: cutroom/profiles.py has no `{k}` there")
        v = v[k]
    if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], str):
        v = v[1]
    return v


def flat(v):
    """A value as its numbers and its names, in order."""
    if isinstance(v, bool) or v is None or isinstance(v, dict):
        raise KeyError("names no number: it holds " + repr(v))
    if isinstance(v, (int, float)):
        return [float(v)], []
    if isinstance(v, str):
        return [], [v]
    numbers, names = [], []
    for x in v:
        n, s = flat(x)
        numbers += n
        names += s
    return numbers, names


def number_problems(texts, table):
    """Every keyed number of the pages that differs from the table, as a sentence."""
    problems = []
    for name, text in texts.items():
        for rows in tables(text):
            head = rows[0]
            if KEY_COLUMN not in head or NUMBER_COLUMN not in head:
                continue
            k, n = head.index(KEY_COLUMN), head.index(NUMBER_COLUMN)
            for row in rows[1:]:
                key = row[k].strip("`")
                try:
                    numbers, names = flat(lookup(key, table))
                except KeyError as e:
                    problems.append(f"{name}: {e.args[0]}")
                    continue
                cell = row[n]
                if "percent" in cell:
                    numbers = [x * 100 for x in numbers]
                elif re.search(r"\bms\b", cell) and not key.endswith("Ms"):
                    numbers = [x * 1000 for x in numbers]
                page = said(cell)
                if len(page) != len(numbers) or not all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
                                                        for a, b in zip(page, numbers)):
                    problems.append(f"{name}: `{key}` is {lookup(key, table)!r} in cutroom/profiles.py; the page says "
                                    f"\"{cell}\"")
                for s in names:
                    if f"`{s}`" not in cell:
                        problems.append(f"{name}: `{key}` holds `{s}`; the page says \"{cell}\"")
    return problems


def audience_problems(text, table):
    """audiences.md's profiles table, placements table and sources against the table's own words."""
    problems, seen = [], set()
    heads = {h: r for r, h in table.TABLE_ROWS}
    for rows in tables(text):
        if rows[0][1:] == [f"`{p}`" for p in table.AUDIENCES]:
            seen.add("profiles")
            for row in rows[1:]:
                r = heads.get(row[0])
                if r is None:
                    problems.append(f"audiences.md: `{row[0]}` is not a row of DESIGN-2.md 4.2")
                    continue
                heads.pop(row[0])
                for p, cell in zip(table.AUDIENCES, row[1:]):
                    if cell != table.words(p, r):
                        problems.append(f"audiences.md: {p}'s `{r}` is \"{table.words(p, r)}\" in cutroom/profiles.py; "
                                        f"the page says \"{cell}\"")
        if rows[0] == PLACEMENT_HEAD:
            seen.add("placements")
            left = set(table.PLACEMENTS)
            for row in rows[1:]:
                name = row[0].strip("`")
                if name not in table.PLACEMENTS:
                    problems.append(f"audiences.md: `{name}` is not a placement")
                    continue
                left.discard(name)
                for (r, _), cell in zip(table.PLACEMENT_ROWS, row[1:]):
                    v = table.PLACEMENTS[name][r]
                    words = v[0] if isinstance(v, tuple) else v
                    if cell != words:
                        problems.append(f"audiences.md: {name}'s `{r}` is \"{words}\" in cutroom/profiles.py; the page "
                                        f"says \"{cell}\"")
            problems += [f"audiences.md: the placements table leaves out `{n}`" for n in sorted(left)]
    problems += [f"audiences.md: the profiles table leaves out \"{h}\"" for h in heads if "profiles" in seen]
    problems += [f"audiences.md: holds no {t} table" for t in ("profiles", "placements") if t not in seen]
    sources = dict(re.findall(r"^- \*\*`(\w+)`\.\*\* (.+)$", text, re.M))
    for p in ["attention", *table.AUDIENCES]:
        if sources.get(p) != table.PROFILES[p]["from"]:
            problems.append(f"audiences.md: where `{p}`'s values come from differs from cutroom/profiles.py")
    return problems


def problems_of(texts, table):
    return audience_problems(texts["references/audiences.md"], table) + number_problems(texts, table)


CODE = re.compile(r"```.*?```|`[^`\n]+`", re.S)
VERB = re.compile(r"(?:^|(?<=[\s/(;|&$\"'`]))cutroom[ \t]+([a-z][\w-]*)", re.M)
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
PAGE = re.compile(r"(?:references|workflows|edit|docs/research)/[\w.-]+\.md|(?:SKILL|README|AGENTS)\.md")
SCRIPT = re.compile(r"\$CR/(?:scripts|cutroom)/[\w-]+\.(?:py|sh|swift)|-m cutroom\.\w+")


def link_problems(texts, root=ROOT, verbs=TABLE):
    problems = []
    for name, text in texts.items():
        code = "\n".join(CODE.findall(text))
        problems += [f"{name}: `cutroom {v}` is not a verb of cutroom/cli.py" for v in VERB.findall(code) if v not in verbs]
        for target in LINK.findall(text):
            if re.match(r"[a-z]+:|#", target):
                continue
            if not (root / name).parent.joinpath(target.split("#")[0]).exists():
                problems.append(f"{name}: links to {target}, which does not exist")
        for span in CODE.findall(text) if not name.startswith("docs/research/") else []:  # the reports quote other
            for page in PAGE.findall(span):                                                   # repositories' paths
                if re.fullmatch(r"`?(?:\.\./)?" + re.escape(page) + "`?", span) and not (root / page).is_file():
                    problems.append(f"{name}: names {page}, which does not exist")
        problems += [f"{name}: runs `{s}` itself, where a verb of cutroom runs it" for s in SCRIPT.findall(code)]
    return problems


def hydra_repository():
    """Hydra's repository on this Mac: the folder above $HYDRA_SKILLS's plugin/skills, else None."""
    skills = os.environ.get("HYDRA_SKILLS")
    if skills and Path(skills).expanduser().parts[-2:] == ("plugin", "skills"):
        return Path(skills).expanduser().parents[1]
    return None


def hydra_paths(text):
    """The Hydra pages a page names: each `a/b.md` in code whose first folder is not cutroom's own."""
    spans = [s.strip("`") for s in re.findall(r"`[^`\n]+`", text)]
    return [s for s in spans if re.fullmatch(r"[\w.-]+(?:/[\w.-]+)+\.md", s) and s.split("/")[0] not in OWN]


def hydra_problems(text, hydra):
    problems, read = [], []
    paths = list(dict.fromkeys(hydra_paths(text)))
    if len(paths) < 9:
        problems.append(f"attention.md names {len(paths)} Hydra pages; its map names nine")
    for p in paths:
        found = next((f for f in (hydra / "plugin" / "skills" / p, hydra / p) if f.is_file()), None)
        if found is None:
            problems.append(f"attention.md names {p}, which is neither in Hydra's plugin/skills nor at its top")
        else:
            read.append(found.read_text())
    for kind, rest in dict.fromkeys(re.findall(r"`(route|form|hook|layout|caption):([\w-]+)`", text)):
        if not any(f"`{kind}:{rest}`" in t for t in read):
            problems.append(f"attention.md names `{kind}:{rest}`, which none of the Hydra pages it names holds")
    return problems


class Numbers(unittest.TestCase):
    """A number in a page that differs from cutroom/profiles.py fails."""

    def setUp(self):
        self.texts = pages()

    def test_the_pages_say_the_tables_numbers(self):
        self.assertEqual(problems_of(self.texts, P), [])

    def test_every_page_with_numbers_keys_them(self):
        keyed = {n for n, t in self.texts.items() for rows in tables(t) if KEY_COLUMN in rows[0]}
        for page in ("audiences", "joins", "captions", "broll", "titles", "voice", "music", "selection", "review",
                     "longform"):
            self.assertIn(f"references/{page}.md", keyed)

    def test_a_changed_number_in_a_page_fails(self):
        joins = self.texts["references/joins.md"]
        row = next(line for line in joins.splitlines() if "`DUCK.underVoice`" in line)
        changed = {**self.texts, "references/joins.md": joins.replace(row, row.replace("12 LU", "13 LU"))}
        self.assertNotEqual(row, row.replace("12 LU", "13 LU"))
        self.assertEqual([p.split(" is ")[0] for p in problems_of(changed, P)], ["references/joins.md: `DUCK.underVoice`"])
        audiences = self.texts["references/audiences.md"]
        changed = {**self.texts, "references/audiences.md": audiences.replace("| 15 to 40 s, or the brief's |",
                                                                               "| 15 to 45 s, or the brief's |")}
        self.assertEqual(len(problems_of(changed, P)), 1)

    def test_a_changed_number_in_the_table_fails(self):
        source = (ROOT / "cutroom" / "profiles.py").read_text()
        for old, new, named in (('"underVoice": 12,', '"underVoice": 13,', "`DUCK.underVoice`"),
                                ('"15 to 40 s, or the brief\'s", [15, 40]', '"15 to 45 s, or the brief\'s", [15, 45]',
                                 "stream's `length`")):
            with self.subTest(change=new):
                self.assertEqual(source.count(old), 1)
                table = types.ModuleType("profiles_copy")
                exec(compile(source.replace(old, new), "profiles_copy.py", "exec"), table.__dict__)
                found = problems_of(self.texts, table)
                self.assertTrue(any(named in p for p in found), found)


class VerbsAndLinks(unittest.TestCase):
    """Every verb a page names exists, every page it links to exists and no page runs a script a verb runs."""

    def test_the_pages_name_verbs_and_pages_that_exist(self):
        self.assertEqual(link_problems(pages()), [])

    def test_a_verb_or_a_page_that_does_not_exist_fails(self):
        texts = {"references/x.md": "Run `cutroom rendr DIR/plan.json`, read [the plan](plan.md) and "
                                    "`references/nothing.md`, then `\"$CR/scripts/render.py\" plan.json` and "
                                    "`python -m cutroom.edl plan.json`."}
        self.assertEqual(len(link_problems(texts)), 4)
        self.assertEqual(link_problems({"references/x.md": "`cutroom render DIR/plan.json`, [the plan](plan.md)"}), [])


class HydrasPaths(unittest.TestCase):
    """Every Hydra page references/attention.md names exists in Hydra's repository."""

    def test_attention_names_pages_hydra_holds(self):
        hydra = hydra_repository()
        if not (hydra and (hydra / "plugin" / "skills").is_dir()):
            self.skipTest("Hydra's repository is not on this Mac, so its paths cannot be checked here. Set HYDRA_SKILLS "
                          "to the plugin/skills folder of a copy of Hydra's repository to check them.")
        self.assertEqual(hydra_problems((ROOT / "references" / "attention.md").read_text(), hydra), [])


if __name__ == "__main__":
    unittest.main()
