# SPDX-License-Identifier: Apache-2.0
"""Embed the exact shared source bytes and all independently observed outcomes.

python -B -m formal.experiments.header_tables NATIVE EXIT PAIR --out /tmp/HeaderTables.lean
cd formal/lean && lake env lean -j1 -s 131072 /tmp/HeaderTables.lean

The Python capture ties source files to the compilers and their results.
No syntax tree, environment, or matched symbol is an input to Lean.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from . import header_exit, header_native, header_pair

HEADER = """\
/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderCheck
import AbiLean.HeaderExit
import AbiLean.HeaderSuite

namespace AbiLean.HeaderTables
open HeaderRaw HeaderCheck HeaderWitness
open HeaderLex (Bytes)
open SourceProjection (Mechanism mechanisms)
open CoverageTransfer (Compatible)
open HeaderContract (semantics keep)

set_option maxRecDepth 12000
set_option maxHeartbeats 8000000

def results (x : Files) := (inspect x).map fun r => (r.before,r.after)
"""

PROOFS = """\
theorem checked :
    ∀ item ∈ cases, results item.1 = some item.2 := by decide +kernel

theorem actual :
    ∀ item ∈ cases, Domain item.1 ∧
      ∃ r, Checked item.1 r ∧ (r.before,r.after) = item.2 ∧
        (Compatible semantics (keep .source) item.1 ↔ r.after ≠ none) ∧
        (Compatible semantics (keep .rebuiltBehavior) item.1 ↔ r.after = some r.before) := by
  intro item mem
  obtain ⟨r,hit,eq⟩ := Option.map_eq_some'.mp (checked item mem)
  have valid := inspect_iff.mp hit
  exact ⟨supported_iff.mpr ⟨r,hit⟩,r,valid,eq,source valid,behavior valid⟩

/-- The index counts the root, then each field, then the result. -/
def samples : List (Files × Site) :=
  [(cfgAbsent,⟨0,.missingName⟩),(cfgScalar,⟨1,.nonRecord⟩),
   (cfgMissing,⟨2,.missingField⟩),(cfgAggregate,⟨3,.nonInteger⟩),
   (cfgChanged,⟨3,.changedInteger⟩)]

theorem occurs : ∀ pair ∈ samples, (inspect pair.1).bind Report.site = some pair.2 := by
  decide +kernel

theorem necessary (labels : List Mechanism)
    (covers : ∀ x w, Domain x → Local x w → w.cause ∈ labels) :
    mechanisms ⊆ labels := by
  intro m mem
  have all : ∀ k ∈ mechanisms, k ∈ samples.map (fun row => row.2.cause) := by decide +kernel
  obtain ⟨p,member,rfl⟩ := List.mem_map.mp (all m mem)
  obtain ⟨r,hit,site⟩ := Option.bind_eq_some.mp (occurs p member)
  exact HeaderCheck.necessary covers hit site

theorem statuses :
    results exitZero = some (0,some 256) ∧
    results exitMax = some (255,some 2147483647) ∧
    HeaderExit.status 0 = HeaderExit.status 256 ∧
    HeaderExit.status 255 = HeaderExit.status 2147483647 := by decide +kernel

theorem sibling :
    results pairSibling = some (37,some 37) ∧
    (elaborate pairSibling.old).map HeaderSuite.clients = some (siblingTests.map Prod.fst) ∧
    (∀ e ∈ siblingTests,
      results ⟨e.1,pairSibling.old,pairSibling.replacement⟩ = some (e.2.1,some e.2.2)) ∧
    HeaderSuite.all false pairSibling.old pairSibling.replacement = some true ∧
    HeaderSuite.all true pairSibling.old pairSibling.replacement = some false := by
  decide +kernel

theorem sibling_all_clients :
    HeaderSuite.Preserves false pairSibling.old pairSibling.replacement ∧
    ¬ HeaderSuite.Preserves true pairSibling.old pairSibling.replacement := by
  obtain ⟨⟨a,old⟩,⟨b,new⟩⟩ := HeaderSuite.supported.mp ⟨true,sibling.2.2.2.1⟩
  refine ⟨(HeaderSuite.complete old new).mp sibling.2.2.2.1,fun h => ?_⟩
  have hit := (HeaderSuite.complete old new).mpr h
  rw [sibling.2.2.2.2] at hit
  cases hit

#print axioms sibling
#print axioms sibling_all_clients
#print axioms checked
#print axioms actual
#print axioms occurs
#print axioms necessary
#print axioms statuses
end AbiLean.HeaderTables
"""


def generate(native: Path | None, exits: Path | None, pair: Path | None) -> str:
    """Without archives, check the fixed expectations in compiler-free CI."""
    if native is None and exits is None and pair is None:
        rows = header_native.samples()
        counts = header_exit.FILES
        siblings = [
            (header_pair.CLIENTS[key], *values)
            for key, values in header_pair.STATUS.items()
        ]
    elif native is not None and exits is not None and pair is not None:
        rows = header_native.load(native)
        header_exit.replay(exits)
        counts = {key: (exits / key).read_bytes() for key in header_exit.FILES}
        siblings = header_pair.load(pair)
    else:
        raise ValueError("pass all three capture directories or none")
    lines = [HEADER.rstrip()]
    literals: dict[bytes, str] = {}

    def source(blob: bytes) -> str:
        if blob not in literals:
            key = f"blob{len(literals)}"
            literals[blob] = key
            lines.append(f"def {key} : Bytes := {list(blob)}")
        return literals[blob]

    def emit(name: str, client: bytes, old: bytes, new: bytes) -> None:
        files = ",".join(source(data) for data in (client, old, new))
        lines.append(f"def {name} : Files := ⟨{files}⟩")

    cases = []
    for name, client, old, new, before, after in rows:
        emit(name, client, old, new)
        value = "none" if after is None else f"some {after}"
        cases.append(f"({name},{before},{value})")
    lines.append(
        "def cases : List (Files × Int × Option Int) := [\n  "
        + ",\n  ".join(cases)
        + "]"
    )
    for label, (lo, hi) in header_exit.PAIRS.items():
        emit(
            "exit" + label.title(),
            counts["client.txt"],
            counts[f"v{lo}.h"],
            counts[f"v{hi}.h"],
        )
    samples = [
        f"({source(client)},{before},{after})" for client, before, after in siblings
    ]
    lines.append(
        "def siblingTests : List (Bytes × Int × Int) := [" + ", ".join(samples) + "]"
    )
    return "\n\n".join([*lines, PROOFS])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path, nargs="?")
    parser.add_argument("exits", type=Path, nargs="?")
    parser.add_argument("pair", type=Path, nargs="?")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(generate(args.native, args.exits, args.pair), encoding="utf-8")


if __name__ == "__main__":
    main()
