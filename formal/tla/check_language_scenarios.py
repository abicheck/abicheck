"""Compare terminal TLC states with Lean exports and native ELF observations."""

import argparse
import csv
import shutil
import subprocess
import tempfile
from pathlib import Path

from formal.experiments.language_scenarios import TABLE
from formal.experiments.mixed_upgrade import replay
from formal.tla.compare_tlc import parse_dot

HERE = Path(__file__).resolve().parent


def graph(jar, work, model, mutation=None):
    source = (HERE / f"{model}.tla").read_text()
    if mutation:
        old, new = mutation
        if source.count(old) != 1:
            raise ValueError(old)
        source = source.replace(old, new)
    (work / f"{model}.tla").write_text(source)
    shutil.copy(HERE / f"{model}.cfg", work)
    out = work / "states.dot"
    proc = subprocess.run(
        [
            "java",
            "-cp",
            str(jar),
            "tlc2.TLC",
            "-dump",
            "dot,actionlabels",
            str(out),
            model,
        ],
        cwd=work,
        text=True,
        capture_output=True,
    )
    if mutation:
        if proc.returncode != 12 or "Invariant Correct is violated" not in proc.stdout:
            raise RuntimeError(proc.stdout + proc.stderr)
        return []
    if proc.returncode:
        raise RuntimeError(proc.stdout + proc.stderr)
    states = parse_dot(out.read_text(), lambda s: tuple(sorted(s.items()))).states
    print(f"{model} verified {len(states)} states")
    return list(map(dict, states))


def check(jar, work):
    graph(jar, work, "PointerCall")
    states = graph(jar, work, "QualifierUpgrade")

    def mask(q):
        return int(bool(q & {"const", "inner"})) + 2 * int(
            bool(q & {"volatile", "leaf"})
        )

    actual = {
        (
            s["family"],
            int(s["returns"]),
            mask(s["old"]),
            mask(s["new"]),
            mask(s["client"]),
            s["phase"],
        )
        for s in states
        if s["phase"] not in {"baseline", "upgrade"}
    }
    expected = {
        (row[0], *map(int, row[1:5]), row[5])
        for row in csv.reader(TABLE.read_text().splitlines())
        if row[0] in {"qual", "callback", "nested"}
    }
    if actual != expected:
        raise ValueError(actual ^ expected)
    states = graph(jar, work, "MixedUpgrade")
    actual = {
        (s["provider"], s["shim"], s["client"], s["outcome"])
        for s in states
        if s["phase"] == "observed"
    }
    expected = {tuple(row[1:]) for row in replay("gcc", work) if row[1:3] != [0, 0]}
    if actual != expected:
        raise ValueError(actual ^ expected)
    for mutant in [
        (
            r"IF returns THEN api \subseteq client ELSE client \subseteq api",
            r"IF returns THEN client \subseteq api ELSE api \subseteq client",
        ),
        (r'(family # "nested" \/ LeafMatches(api))', "TRUE"),
        ('IF Fits(old) THEN "upgrade" ELSE "inapplicable"', '"upgrade"'),
    ]:
        graph(jar, work, "QualifierUpgrade", mutant)
    print("All three mutants violated Correct")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(args.jar.resolve(), Path(directory))
