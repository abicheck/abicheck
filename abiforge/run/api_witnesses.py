"""Measure the declaration pairs of ``abiforge.model.api_witnesses``.

Both releases and the client are built with one compiler. The client linked to
the old release runs against the new one (``old_client``), and its source is
compiled and linked against the new release (``rebuilt``). Usage::

    python -m abiforge.run.api_witnesses [--compiler g++] [NAME ...]

prints ``witness,old_client,rebuilt`` lines, to compare with
``formal/fixtures/api_witnesses.csv``, which Lean computed.
"""

from __future__ import annotations

import argparse
import csv
import tempfile
from pathlib import Path

from abiforge.model.api_witnesses import WITNESSES, Witness
from abiforge.run.exec import _compile, _run

LEAN = Path(__file__).resolve().parents[2] / "formal" / "fixtures" / "api_witnesses.csv"
_FLAGS = ("-w", "-O0")


def computed() -> dict[str, tuple[str, str]]:
    """What Lean computed, by witness."""
    with LEAN.open(encoding="utf-8", newline="") as f:
        return {
            r["witness"]: (r["old_client"], r["rebuilt"]) for r in csv.DictReader(f)
        }


def _client(w: Witness) -> str:
    return (
        f'#include "lib.h"\n#include <cstdio>\n{w.client_decl}\n'
        f'int main() {{ int r = 0; {w.client} std::printf("%d\\n", r); }}\n'
    )


def _release(w: Witness, side: int, where: Path, compiler: str) -> None:
    where.mkdir()
    (where / "lib.h").write_text(f"#pragma once\n{w.header[side]}\n", encoding="utf-8")
    source = where / "lib.cpp"
    source.write_text(f'#include "lib.h"\n{w.source[side]}\n', encoding="utf-8")
    cmd = [
        compiler,
        f"-std={w.std}",
        *_FLAGS,
        "-shared",
        "-fPIC",
        "-Wl,-soname,libw.so",
    ]
    if w.script[side]:
        script = where / "lib.map"
        script.write_text(w.script[side], encoding="utf-8")
        cmd.append(f"-Wl,--version-script={script}")
    built = _compile([*cmd, "-o", str(where / "libw.so"), str(source)], w.name)
    if built.returncode:
        raise ValueError(f"{w.name}: the library does not build\n{built.stderr}")


def measure(w: Witness, compiler: str) -> tuple[str, str]:
    """``(old_client, rebuilt)`` as *compiler* and the dynamic linker show it."""
    with tempfile.TemporaryDirectory(prefix="api-witness-") as tmp:
        sides = [Path(tmp) / "old", Path(tmp) / "new"]
        for side, where in enumerate(sides):
            _release(w, side, where, compiler)
        source = Path(tmp) / "client.cpp"
        source.write_text(_client(w), encoding="utf-8")

        def link(where: Path) -> tuple[bool, str]:
            exe = where / "client"
            cmd = [
                compiler,
                f"-std={w.std}",
                *_FLAGS,
                "-I",
                str(where),
                "-o",
                str(exe),
                str(source),
            ]
            done = _compile([*cmd, "-L", str(where), "-lw"], w.name)
            return done.returncode == 0, done.stderr

        ok, error = link(sides[0])
        if not ok:
            raise ValueError(
                f"{w.name}: the client is not one of the old release\n{error}"
            )
        before = _run(sides[0] / "client", sides[0])
        if before.rc != 0:
            raise ValueError(f"{w.name}: the client fails on its own release")
        # What the loader says about versions is no part of the client's answer.
        after = _run(sides[0] / "client", sides[1])
        same = (after.rc, after.stdout) == (before.rc, before.stdout)
        if not link(sides[1])[0]:
            rebuilt = "rejects"
        else:
            again = _run(sides[1] / "client", sides[1])
            rebuilt = "accepts" if again.key() == before.key() else "differs"
        return "keeps" if same else "breaks", rebuilt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--compiler", default="g++")
    args = parser.parse_args(argv)
    lean = computed() if LEAN.exists() else {}
    wrong = 0
    for w in WITNESSES:
        if args.names and w.name not in args.names:
            continue
        got = measure(w, args.compiler)
        note = "" if lean.get(w.name) == got else f"   <-- Lean {lean.get(w.name)}"
        wrong += bool(note)
        print(f"{w.name},{got[0]},{got[1]}{note}", flush=True)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
