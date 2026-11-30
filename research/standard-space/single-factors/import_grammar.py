"""Index the production heads in the pinned HTML Annex A renderings."""

import argparse
import csv
import html
import re
from pathlib import Path

DRAFTS = ("n3337", "n4140", "n4659", "n4861", "n4950")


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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory", type=Path, help="contains <draft>.html for each pinned revision"
    )
    args = parser.parse_args()
    sources = {
        d: productions((args.directory / (d + ".html")).read_text()) for d in DRAFTS
    }
    with Path(__file__).with_name("grammar.csv").open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(("production", *DRAFTS))
        for name in sorted(set.union(*sources.values())):
            writer.writerow((name, *(int(name in names) for names in sources.values())))
