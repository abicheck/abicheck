# SPDX-License-Identifier: Apache-2.0
"""Hold every way of running one comparison to the same answer.

A workspace holds an old and a new library with their headers. The new side
takes one of several states. For each state a reference run, with an empty
cache and every reuse switched off, states the answer. The other routes run the
same question warm, after other states, in parallel, over damaged caches, from
stored snapshots and so on, and must return the same report and exit code.

The whole report is compared. ``VOLATILE`` lists the only keys left out of every
comparison, and a route that may differ further says where and why.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_process import (
    OTHER_VERSION,
    Answer,
    Session,
    reserialize,
)

SCHEMA = 1
#: Durations and the time of writing. Everything else must agree.
VOLATILE = frozenset(
    {"duration_seconds", "elapsed_s", "extractor.duration_seconds", "created_at"}
)
#: A stored snapshot does not license reading today's sources, and the report
#: says so. It names no library file and carries how the dump was made.
STORED = (
    "old_file",
    "new_file",
    "input_provenance.old.dump",
    "input_provenance.new.dump",
    "pattern_preprocessor_scan",
)
#: The report repeats the path of each library as it was given,
PATHS = ("old_file.path", "new_file.path")
#: and the order of the headers, which is part of the extraction profile.
ORDER = tuple(
    f"input_provenance.{side}.{key}"
    for side in ("old", "new")
    for key in ("profile_fields.header_sequence", "profile_fingerprint")
)
#: Every file gets this time, so that no cache may lean on it.
_STAMP = 1_700_000_000

API = """#include "detail/record.hpp"
#ifdef WIDE
typedef long Count;
#else
typedef int Count;
#endif
namespace api { int use(Record *); Count count(Count); Mode mode(Mode); }
"""
MORE = "namespace api { struct Extra { char a; double b; }; int extra(Extra *); }\n"
SOURCE = """#include "api.hpp"
#include "more.hpp"
int api::use(Record *p) { return p != 0; }
Count api::count(Count n) { return n; }
Mode api::mode(Mode m) { return m; }
int api::extra(Extra *p) { return p != 0; }
"""
RECORD = '#include "mode.hpp"\nstruct Record { int a; int b; int c[2]; };\n'
MODE = "enum Mode { Off = 0, On = 1 };\n"


@dataclass(frozen=True)
class State:
    """What the new side looks like, and whether that differs from the old."""

    name: str
    files: dict[str, str] = field(default_factory=dict)
    options: tuple[str, ...] = ()
    verdict: str = "BREAKING"


#: Same length as the text it replaces wherever that is possible: neither size
#: nor time gives the edit away.
STATES = (
    State("same", verdict="NO_CHANGE"),
    State("transitive", {"detail/record.hpp": RECORD.replace("int a; int b", "int b; int a")}),
    State("deep", {"detail/mode.hpp": MODE.replace("On = 1", "On = 2")}),
    State("array", {"detail/record.hpp": RECORD.replace("c[2]", "c[3]")}),
    State("define", options=("--define", "WIDE=1"), verdict="NO_CHANGE"),
    State("standard", options=("--set", "compile.std=c++20"), verdict="NO_CHANGE"),
    State("contract", options=("--contract", "exports"), verdict="NO_CHANGE"),
    State("shadow", {"first/shadowed.hpp": "struct Shadow { long s; };\n"}),
    State("library", {"api.cpp": SOURCE.replace("int api::extra(Extra *p) { return p != 0; }\n", "")}),
    State("removed", {
        "more.hpp": "namespace api { struct Extra { char a; double b; }; }\n",
        "api.cpp": SOURCE.replace("int api::extra(Extra *p) { return p != 0; }\n", ""),
    }),
)  # fmt: skip
BASE = {
    "api.hpp": '#include "shadowed.hpp"\n' + API + "int shadow(Shadow *);\n",
    "more.hpp": MORE,
    "detail/record.hpp": RECORD,
    "detail/mode.hpp": MODE,
    "second/shadowed.hpp": "struct Shadow { int s; };\n",
    "api.cpp": SOURCE + "int shadow(Shadow *p) { return p != 0; }\n",
}


class Workspace:
    """One directory with both sides. The paths never change, the text does."""

    def __init__(self, root: Path, driver: str, *, debug: bool = False) -> None:
        self.root = root
        self.driver = driver
        self.debug = ["-g"] if debug else []
        self.options: tuple[str, ...] = ()
        self._libraries: dict[str, bytes] = {}
        root.mkdir(parents=True)
        self._write("old", STATES[0])
        self.enter(STATES[0])

    def enter(self, state: State) -> None:
        self._write("new", state)
        self.options = state.options

    def _write(self, side: str, state: State) -> None:
        folder = self.root / side / "include"
        texts = {k: v for k, v in state.files.items() if k != "api.cpp"}
        source = state.files.get("api.cpp")
        shutil.rmtree(folder / "first", ignore_errors=True)
        for name, text in {**BASE, **texts, "first/.keep": ""}.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            os.utime(path, (_STAMP, _STAMP))
        library = self.root / side / "libapi.so"
        if state.name not in self._libraries:
            cpp = self.root / side / "build.cpp"
            body = BASE["api.cpp"]
            if source is not None:
                body = source + "int shadow(Shadow *p) { return p != 0; }\n"
            cpp.write_text(body, encoding="utf-8")
            subprocess.run(
                [self.driver, "-shared", "-fPIC", "-w", *self.debug]
                + ["-fpermissive"] * (self.driver == "g++")
                + [f"-I{folder}", f"-I{folder}/first", f"-I{folder}/second"]
                + [str(cpp), "-o", str(library)],
                check=True,
                capture_output=True,
            )
            self._libraries[state.name] = library.read_bytes()
            cpp.unlink()
        library.write_bytes(self._libraries[state.name])
        os.utime(library, (_STAMP, _STAMP))

    def side(
        self, side: str, root: Path | str = ".", *, swap: bool = False
    ) -> list[str]:
        """The headers and include path of one side, headers in either order."""
        folder = f"{root}/{side}/include"
        headers = [f"{folder}/api.hpp", f"{folder}/more.hpp"]
        if swap:
            headers.reverse()
        return [
            *(a for h in headers for a in ("--header", f"{side}={h}")),
            *("--include", f"{side}={folder}/first"),
            *("--include", f"{side}={folder}/second"),
        ]

    def arguments(self, root: Path | str = ".", *, swap: bool = False) -> list[str]:
        return [
            *(f"{root}/{side}/libapi.so" for side in ("old", "new")),
            *self.side("old", root, swap=swap),
            *self.side("new", root, swap=swap),
            *self.options,
        ]


def project(answer: Answer, *roots: Path, without: tuple[str, ...] = ()) -> Any:
    """*answer* with the volatile keys out and each root spelled alike."""
    # A report spells a path as the host does, or with forward slashes.
    spelled = sorted(
        {s for r in roots for s in (str(r), r.as_posix())}, key=len, reverse=True
    )

    def walk(value: Any, path: str) -> Any:
        if isinstance(value, dict):
            return {
                k: walk(v, f"{path}.{k}" if path else k)
                for k, v in value.items()
                if k not in VOLATILE and (f"{path}.{k}" if path else k) not in without
            }
        if isinstance(value, list):
            return [walk(v, path) for v in value]
        if isinstance(value, str):
            for root in spelled:
                value = value.replace(root, "<root>")
        return value

    return {"exit": answer.exit, "report": walk(answer.report, "")}


def without_run_ids(answer: Answer) -> Answer:
    """*answer* with each ``finding_id`` replaced by its position.

    That id is one report's own and hashes the absolute path of a declaration.
    ``canonical_finding_id`` is the one that must survive a move and is kept.
    """
    text = json.dumps(answer.report)
    for number, change in enumerate(answer.report["changes"]):
        text = text.replace(f'"{change["finding_id"]}"', f'"finding {number}"')
    report = json.loads(text)
    receipt = report["contract_context"]["decision_receipt"]
    receipt["relevance_by_finding"] = dict(
        sorted(receipt["relevance_by_finding"].items())
    )
    return Answer(answer.exit, report)


def differences(a: Any, b: Any, path: str = "") -> Iterator[str]:
    """Where two projections differ, as readable lines."""
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            here = f"{path}.{key}"
            if key not in a or key not in b:
                yield f"{here}: only {'second' if key in b else 'first'}"
            else:
                yield from differences(a[key], b[key], here)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            yield from differences(x, y, f"{path}[{i}]")
    elif type(a) is not type(b) or a != b:
        yield f"{path}: {str(a)[:120]} | {str(b)[:120]}"


@dataclass
class Campaign:
    root: Path
    workspace: Workspace
    jobs: int = 4
    comparisons: list[dict[str, Any]] = field(default_factory=list)
    truth: dict[str, Answer] = field(default_factory=dict)
    _count: int = 0

    def path(self, stem: str, suffix: str = ".json") -> Path:
        self._count += 1
        folder = self.root / "reports"
        folder.mkdir(exist_ok=True)
        return folder / f"{self._count:03}-{stem}{suffix}"

    def cache(self, name: str) -> Path:
        return self.root / "caches" / name

    def session(self, cache: str, **changes: Any) -> Session:
        return Session(self.cache(cache), self.workspace.root, **changes)

    def ask(self, cache: str, stem: str = "answer", **changes: Any) -> Answer:
        return self.session(cache, **changes).compare(
            self.workspace.arguments(), self.path(stem)
        )

    def expect(
        self,
        route: str,
        state: State,
        got: Answer,
        *roots: Path,
        without: tuple[str, ...] = (),
        moved: bool = False,
        want: Answer | None = None,
    ) -> None:
        """Record how *got* compares with the reference answer for *state*."""
        want = want or self.truth[state.name]
        if moved:
            want, got = without_run_ids(want), without_run_ids(got)
        places = (self.workspace.root, *roots)
        found = list(
            differences(
                project(want, *places, without=without),
                project(got, *places, without=without),
            )
        )
        self.comparisons.append(
            {"route": route, "state": state.name, "differences": found[:20]}
        )

    # The routes. Each owns its caches.

    def references(self) -> None:
        for state in STATES:
            self.workspace.enter(state)
            answer = self.ask(f"reference-{state.name}", "reference", reference=True)
            if answer.report["verdict"] != state.verdict:
                raise ValueError(f"{state.name}: {answer.report['verdict']}")
            self.truth[state.name] = answer
            # A second reference run under another hash seed.
            again = self.ask(
                f"reference-{state.name}", "again", reference=True, hash_seed="7"
            )
            self.expect("hash seed", state, again)
        answers = [json.dumps(project(a)) for a in self.truth.values()]
        if len(set(answers)) != len(answers):
            raise ValueError("two states share an answer, so neither checks a cache")

    def sequences(self, seed: int, steps: int) -> None:
        by = {s.name: s for s in STATES}
        plans = {
            "A B C A": ["same", "transitive", "deep", "same"],
            "A B A B": ["transitive", "array", "transitive", "array"],
            "options": ["define", "same", "standard", "contract", "standard", "define"],
            "include path": ["shadow", "same", "shadow"],
            "library": ["library", "same", "removed", "library"],
        }
        rng = random.Random(seed)
        plans[f"walk {seed}"] = [rng.choice(sorted(by)) for _ in range(steps)]
        for route, names in plans.items():
            for number, name in enumerate(names):
                self.workspace.enter(by[name])
                got = self.ask(f"sequence-{route.replace(' ', '-')}", "step")
                self.expect(f"sequence {route}, step {number}", by[name], got)

    def runs(self) -> None:
        """One state, asked cold, warm, repeatedly and by many at once."""
        for state in (STATES[1], STATES[4]):
            self.workspace.enter(state)
            name = f"runs-{state.name}"
            for route in ("cold", "warm"):
                self.expect(route, state, self.ask(name, route))
            reports = [self.path("repeat") for _ in range(3)]
            for number, got in enumerate(
                self.session(f"{name}-process").repeated(
                    self.workspace.arguments(), reports
                )
            ):
                self.expect(f"one process, run {number}", state, got)
            with ThreadPoolExecutor(self.jobs) as pool:
                asked = [
                    pool.submit(self.ask, f"{name}-parallel", "parallel")
                    for _ in range(self.jobs)
                ]
                for number, future in enumerate(asked):
                    self.expect(f"in parallel, {number}", state, future.result())
            self.expect("after parallel", state, self.ask(f"{name}-parallel", "after"))

    def places(self) -> None:
        """The same tree under other names."""
        state = STATES[1]
        self.workspace.enter(state)
        root = self.workspace.root
        shared = self.session("places")
        absolute = shared.compare(self.workspace.arguments(root), self.path("absolute"))
        self.expect("absolute paths", state, absolute, without=PATHS)
        dotted = self.workspace.arguments(f"../{root.name}/./old/..")
        self.expect(
            "unnormalized paths",
            state,
            shared.compare(dotted, self.path("dotted")),
            without=PATHS,
        )
        link = self.root / "link"
        link.symlink_to(root, target_is_directory=True)
        linked = shared.compare(self.workspace.arguments(link), self.path("link"))
        self.expect("through a symlink", state, linked, link, without=PATHS)
        copy = self.root / "another place" / "checkout"
        shutil.copytree(root, copy)
        moved = Session(self.cache("places"), copy)
        self.expect(
            "another checkout", state,
            moved.compare(self.workspace.arguments(), self.path("moved")),
            copy, moved=True,
        )  # fmt: skip
        # A link that starts to point elsewhere is an edit of the headers.
        other = self.root / "second" / "checkout"
        self.workspace.enter(STATES[0])
        shutil.copytree(root, other)
        self.workspace.enter(state)
        link.unlink()
        link.symlink_to(other, target_is_directory=True)
        retargeted = shared.compare(self.workspace.arguments(link), self.path("link"))
        self.expect(
            "symlink retargeted",
            STATES[0],
            retargeted,
            link,
            other,
            without=PATHS,
            moved=True,
        )

    def order(self) -> None:
        """Headers given in the other order, against a run in that order."""
        for state in (STATES[1], STATES[3]):
            self.workspace.enter(state)
            swapped = self.workspace.arguments(swap=True)
            got = self.session("order").compare(swapped, self.path("swapped"))
            self.expect("headers in the other order", state, got, without=ORDER)

    def stored(self) -> None:
        for state in STATES[:5]:
            self.workspace.enter(state)
            session = self.session("stored")
            snapshots = []
            for side in ("old", "new"):
                plain = [x.removeprefix(f"{side}=") for x in self.workspace.side(side)]
                plain += self.workspace.options
                snapshots.append(
                    session.dump(
                        [f"{side}/libapi.so", *plain, "--label", side],
                        self.path(f"snapshot-{side}"),
                    )
                )
            got = session.compare([str(s) for s in snapshots], self.path("stored"))
            self.expect("stored snapshots", state, got, without=STORED)
            for _ in range(2):
                snapshots = [
                    reserialize(s, self.path("stored-again")) for s in snapshots
                ]
            got = session.compare([str(s) for s in snapshots], self.path("stored"))
            self.expect("stored three times", state, got, without=STORED)
            mixed = ["old/libapi.so", str(snapshots[1]), *self.workspace.side("old")]
            mixed += self.workspace.options
            got = session.compare(mixed, self.path("mixed"))
            self.expect("live against stored", state, got, without=STORED)

    def directories(self) -> None:
        """Three libraries at once, one after another and side by side."""
        state = STATES[3]
        self.workspace.enter(state)
        folder = self.root / "release"
        for side in ("old", "new"):
            (folder / side).mkdir(parents=True)
            for name in ("liba.so", "libb.so", "libc.so"):
                shutil.copy(
                    self.workspace.root / side / "libapi.so", folder / side / name
                )
        given = [
            str(folder / "old"),
            str(folder / "new"),
            *self.workspace.arguments()[2:],
        ]

        def ask(cache: str, jobs: int, reference: bool = False) -> Answer:
            session = self.session(
                cache, reference=reference, extra={"ABICHECK_MEMBER_JOBS": str(jobs)}
            )
            return session.compare(given, self.path("release"))

        want = ask("release-reference", 1, reference=True)
        if want.exit != 4 or len(want.report["libraries"]) != 3:
            raise ValueError("the release reference did not compare three libraries")
        for route, got in (
            ("release, one worker", ask("release-one", 1)),
            ("release, three workers", ask("release-three", 3)),
            ("release, three workers, warm", ask("release-three", 3)),
            ("release, one worker, other cache", ask("release-three", 1)),
        ):
            self.expect(route, state, got, want=want)

    def damage(self) -> None:
        """A cache another run left broken, or one of its entries out of place."""
        state = STATES[1]

        def every(cache: Path, change: Callable[[Path], None]) -> int:
            files = [
                p for p in sorted(cache.rglob("*"))
                if p.is_file() and p.suffix != ".lock"
            ]  # fmt: skip
            for path in files:
                change(path)
            return len(files)

        def truncate(path: Path) -> None:
            path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])

        def flip(path: Path) -> None:
            data = bytearray(path.read_bytes())
            if data:
                data[len(data) // 2] ^= 0xFF
            path.write_bytes(bytes(data))

        def drop_sidecar(path: Path) -> None:
            if path.suffix in {".deps", ".sha256", ".declhdr"}:
                path.unlink()

        kinds: dict[str, Callable[[Path], None]] = {
            "truncated": truncate,
            "emptied": lambda p: p.write_bytes(b""),
            "flipped": flip,
            "without sidecars": drop_sidecar,
        }
        for name, change in kinds.items():
            cache = f"damage-{name.replace(' ', '-')}"
            self.workspace.enter(state)
            self.expect("before damage", state, self.ask(cache, "before"))
            if not every(self.cache(cache), change):
                raise ValueError("no cache entry to damage")
            self.expect(f"cache {name}", state, self.ask(cache, name[:5]))
            self.expect(f"cache {name}, then warm", state, self.ask(cache, "warm"))

    def interruptions(self) -> None:
        state = STATES[3]
        self.workspace.enter(state)
        killed = 0
        for number in range(8):
            after = 0.4 + 0.25 * number
            killed += self.session("interrupted").interrupted(
                self.workspace.arguments(), self.path("killed"), after
            )
        if not killed:
            raise ValueError("no run was interrupted")
        self.expect("after interruptions", state, self.ask("interrupted", "after"))
        self.expect("and warm", state, self.ask("interrupted", "warm"))

    def versions(self) -> None:
        """Entries another abicheck version wrote are not this version's."""
        state = STATES[2]
        self.workspace.enter(state)
        session = self.session("versions")
        session.repeated(
            self.workspace.arguments(), [self.path("other")], prelude=OTHER_VERSION
        )
        finished = self.cache("versions") / "abi_check/snapshots/finished"
        before = set(finished.glob("*.zst"))
        self.expect("other version's cache", state, self.ask("versions", "current"))
        if not before or not set(finished.glob("*.zst")) - before:
            raise ValueError("the other version's entry was served")


ROUTES = (
    "sequences", "runs", "places", "order", "stored", "directories", "damage",
    "interruptions", "versions",
)  # fmt: skip


def run(
    out: Path,
    driver: str = "g++",
    *,
    seed: int = 0,
    steps: int = 8,
    routes: tuple[str, ...] = ROUTES,
    debug: bool = False,
) -> dict[str, Any]:
    out = out.resolve()
    out.mkdir(parents=True)
    started = time.monotonic()
    campaign = Campaign(out, Workspace(out / "live", driver, debug=debug))
    campaign.references()
    for route in routes:
        if route == "sequences":
            campaign.sequences(seed, steps)
        else:
            getattr(campaign, route)()
    failed = [c for c in campaign.comparisons if c["differences"]]
    receipt = {
        "schema": SCHEMA,
        "driver": driver,
        "debug": debug,
        "seed": seed,
        "states": {s.name: campaign.truth[s.name].report["verdict"] for s in STATES},
        "routes": sorted({c["route"].split(",")[0] for c in campaign.comparisons}),
        "comparisons": len(campaign.comparisons),
        "failures": failed,
        "seconds": round(time.monotonic() - started, 1),
    }
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--driver", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--steps", type=int, default=8, help="length of the walk")
    parser.add_argument("--debug", action="store_true", help="build with -g")
    parser.add_argument("--route", action="append", choices=ROUTES)
    args = parser.parse_args(argv)
    receipt = run(
        args.out, args.driver, seed=args.seed, steps=args.steps,
        routes=tuple(args.route or ROUTES), debug=args.debug,
    )  # fmt: skip
    print(json.dumps(receipt, indent=2))
    return 1 if receipt["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
