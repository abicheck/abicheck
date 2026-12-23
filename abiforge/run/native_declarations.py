"""Compare C++20 declaration edits against independent compiler and linker results."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import answer, replay_consumer, round_trip_snapshot
from abiforge.coverage import CellRecord, write_record
from abiforge.model.native_declarations import EDITS
from abiforge.run.single_factors import inspect, run


def exercise(root: Path, name: str, compiler: str = "g++") -> dict[str, object]:
    edit = EDITS[name]
    flags = [compiler, "-std=c++20"]
    snapshots = []
    compiled = []
    linked = []
    bindings = []
    for index, header in enumerate((edit.before, edit.after)):
        target = root / str(index)
        target.mkdir(parents=True)
        api, lib = target / "api.hpp", target / "libapi.so"
        api.write_text('extern "C" int anchor();\n' + header + "\n", encoding="utf-8")
        definition = edit.definition.replace(
            "{storage}", "thread_local " if index else ""
        )
        definition = definition.replace(
            "{instantiation}", "" if index else "template struct A<int>;"
        )
        run(
            [*flags, "-shared", "-fPIC", "-x", "c++", "-", "-o", lib],
            target,
            '#include "api.hpp"\nint anchor(){return 1;}\n' + definition,
        )
        result = run(
            [*flags, "-c", "-x", "c++", "-", "-o", "client.o"],
            target,
            '#include "api.hpp"\n'
            + edit.client
            + "\nint main(int argc,char**){return use(argc);}",
            check=False,
        )
        compiled.append(result.returncode == 0)
        if result.returncode and (
            index == 0 or edit.outcome != "compile" or "error:" not in result.stderr
        ):
            raise ValueError(result.stderr)
        # Relink the existing object even when the new source no longer compiles.
        link = run(
            [compiler, root / "0" / "client.o", lib, "-o", "consumer"],
            target,
            check=False,
        )
        linked.append(link.returncode == 0)
        if (
            link.returncode
            and "undefined reference" not in link.stderr
            and "TLS" not in link.stderr
        ):
            raise ValueError(link.stderr)
        if edit.outcome == "weak":
            symbols = run(["nm", "-u", "client.o"], target).stdout
            bindings.append(
                [s.split()[0] for s in symbols.splitlines() if s.endswith("_Z4softv")]
            )
        snap = inspect(lib, api, "castxml", flags[1:], castxml_compiler=compiler)
        if edit.replay:
            client = root / "0" / "consumer.cpp"
            if index == 0:
                client.write_text(
                    '#include "api.hpp"\n' + edit.client, encoding="utf-8"
                )
            replay_consumer(
                snap, api, compiler, client, snapshots[0] if index else None
            )
        snapshots.append(round_trip_snapshot(snap, target / "api.json"))
    if compiled != [True, edit.outcome != "compile"] or linked != [
        True,
        edit.outcome != "link",
    ]:
        raise ValueError(
            f"{name}: unexpected compiler or linker result {compiled}, {linked}"
        )
    if edit.outcome == "weak" and bindings != [["U"], ["w"]]:
        raise ValueError(f"unexpected consumer symbol binding {bindings}")
    old, new = snapshots
    verdict, kinds = answer(old, new)
    if verdict != edit.verdict or edit.kind not in kinds:
        raise ValueError(
            f"{name}: expected {edit.verdict} and {edit.kind}, got {verdict} {sorted(kinds)}"
        )
    reverse = answer(new, old)[1]
    if (
        edit.outcome == "compile"
        and edit.kind in {"TYPE_AGGREGATE_LOST", "FUNC_CONSTEVAL_ADDED"}
        and edit.kind in reverse
    ):
        raise ValueError(f"{name}: relaxation reported as a source break")
    if edit.kind in answer(new, new)[1]:
        raise ValueError(f"{name}: unchanged declaration reported")
    write_record(
        CellRecord(
            tier="language-scenarios",
            cell=f"native/{compiler}/{name}",
            op=f"native:{name}",
            seed="native_declarations",
            config=f"{compiler}/c++20/castxml",
            status="ran",
            cls="agree",
            verdict=verdict,
            produced=tuple(sorted(kinds)),
            expected=(edit.kind,),
        )
    )
    return {
        "name": name,
        "compiled": compiled,
        "linked": linked,
        "verdict": verdict,
        "kinds": sorted(kinds),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        for name in EDITS:
            print(
                json.dumps(
                    exercise(Path(directory) / name, name, args.cxx), sort_keys=True
                )
            )


if __name__ == "__main__":
    main()
