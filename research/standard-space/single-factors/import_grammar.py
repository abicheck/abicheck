"""Index the production heads in the pinned Annex A drafts."""

import argparse
import csv
import html
import re
from pathlib import Path

DRAFTS = ("n3337", "n4140", "n4659", "n4861", "n4950")
WORKING_DRAFT = "n5050"
GRAMMAR = Path(__file__).with_name("grammar.csv")


def productions(document):
    blocks = re.findall(
        r"<(?:pre|div) class='(?:nc)?bnf'[^>]*>(.*?)</(?:pre|div)>", document, re.S
    )
    names = set()
    for block in blocks:
        plain = html.unescape(re.sub("<[^>]+>", "", block)).strip()
        match = re.match(r"([a-zA-Z][\w-]*)\s*:", plain)
        if not match:
            raise ValueError(plain[:100])
        # Some early Annex A blocks contain several left-hand sides.
        names.update(re.findall(r"^([A-Za-z][\w-]*)[ \t]*:", plain, re.M))
    if "translation-unit" not in names:
        raise ValueError("missing translation-unit")
    return names


def draft_source_productions(source):
    """Mirror the draft's bnf copy into std-gram.ext and its Annex A prelude."""
    config = (source / "config.tex").read_text()
    draft = re.search(r"^\\newcommand\{\\docno\}\{([^}]+)\}", config, re.M)
    if draft is None or draft[1] != WORKING_DRAFT.upper():
        raise ValueError(f"expected the {WORKING_DRAFT} source configuration")
    chapters = re.findall(
        r"^\\include\{([^}]+)\}", (source / "std.tex").read_text(), re.M
    )
    names = set()
    for chapter in chapters[: chapters.index("grammar") + 1]:
        environment = "ncbnf" if chapter == "grammar" else "bnf"
        document = (source / f"{chapter}.tex").read_text()
        pattern = rf"\\begin\{{{environment}\}}(.*?)\\end\{{{environment}\}}"
        for block in re.findall(pattern, document, re.S):
            names.update(re.findall(r"\\nontermdef\{([\w-]+)\}", block))
    if "translation-unit" not in names:
        raise ValueError("missing translation-unit")
    return names


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        nargs="?",
        help="optional HTML renderings of the five older drafts",
    )
    parser.add_argument(
        "--cxx26-source",
        type=Path,
        required=True,
        help=f"source/ in the WG21 {WORKING_DRAFT} checkout",
    )
    args = parser.parse_args()
    if args.directory:
        sources = {
            d: productions((args.directory / (d + ".html")).read_text()) for d in DRAFTS
        }
    else:
        with GRAMMAR.open() as file:
            rows = tuple(csv.DictReader(file))
        sources = {
            d: {row["production"] for row in rows if row[d] == "1"} for d in DRAFTS
        }
    sources[WORKING_DRAFT] = draft_source_productions(args.cxx26_source)
    with GRAMMAR.open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("production", *sources))
        for name in sorted(set.union(*sources.values())):
            writer.writerow((name, *(int(name in names) for names in sources.values())))
