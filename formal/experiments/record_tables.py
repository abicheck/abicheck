# SPDX-License-Identifier: Apache-2.0
"""Check the two matched builds only. Lean derives each mixed result."""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

from . import record_denials as denial, record_native as native

OPEN = """\
/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordPolicy

namespace AbiLean.RecordTables
open RecordBuild RecordLoss
open DsoCompleteness (Holds)
open CoverageTransfer (Compatible)
open HeaderContract (semantics keep)
set_option maxRecDepth 50000
set_option maxHeartbeats 20000000

def replay (r : Report) : Nat × Option Nat × Nat :=
  (r.old.row.value.toNat,
   if r.old.link.version = r.replacement.link.version ∧
       r.old.link.symbol = r.replacement.link.symbol
   then (r.old.row.cells[r.replacement.row.pos]?).map Int.toNat
   else none, r.replacement.row.value.toNat)

def Actual (x : Input) (a : Nat) (v : Option Nat) (b : Nat) :=
  Domain x ∧ Compatible semantics (keep .source) x.files ∧
  Holds x.old.elf.app x.file x.old.elf.lib a ∧
  Holds x.replacement.elf.app x.file x.replacement.elf.lib b ∧
  (∀ n, Holds x.old.elf.app x.file x.replacement.elf.lib n ↔ v = some n) ∧
  (Compatible semantics (keep .rebuiltBehavior) x.files ↔ a = b) ∧
  (Preserved x ↔ v = some a)

theorem actual {x : Input} {r : Report} {a b : Nat} {v : Option Nat}
    (checked : check x = some r) (measured : replay r = (a,v,b)) :
    Actual x a v b := by
  have ok := check_iff.mp checked
  simp only [replay,Prod.mk.injEq] at measured
  obtain ⟨rfl,rfl,rfl⟩ := measured
  have mixed := fun n => RecordLink.holds_iff ok.1.link ok.2.link n
  simp only [ok.1.data,ok.2.offset,RecordSource.Row.data,RecordSource.Row.off,
    RecordBytes.at_word ok.1.source.valid] at mixed
  refine ⟨⟨r,ok⟩,ok.header.2.1,(ok.1.execution _).mpr rfl,
    (ok.2.execution _).mpr rfl,fun n => ?_,?_,?_⟩
  · rw [mixed]
    rw [← and_assoc]
    split <;> rename_i h <;> simp [h]
  · rw [ok.rebuilt,ok.2.execution,eq_comm]
  · rw [preserved ok,← ok.returned,mixed]
    rw [← and_assoc]
    split <;> rename_i h <;> simp [h]
"""

CLOSE = """
theorem necessary (labels : List Cause)
    (covers : ∀ x c, Evidence x c → c ∈ labels) : catalog ⊆ labels := by
  intro c _
  cases c with
  | version => exact covers _ _ evidence_version
  | symbol => exact covers _ _ evidence_symbol
  | field => exact covers _ _ evidence_reorder

theorem all_causes (labels : List RecordPolicy.Cause)
    (covers : ∀ x a c, RecordPolicy.Witness x a c → c ∈ labels) :
    RecordPolicy.catalog ⊆ labels := by
  intro c _
  cases c with
  | version => exact covers row_version .binary .version evidence_version
  | symbol => exact covers row_symbol .binary .symbol evidence_symbol
  | displaced => exact covers row_reorder .frozenBehavior .displaced evidence_reorder
  | rebuilt =>
    apply covers row_changed .rebuiltBehavior .rebuilt
    exact ⟨report_changed,check_iff.mp checked_changed,by decide +kernel⟩

theorem wide_status :
    2128394759 % 256 = 7 % 256 ∧ ¬ Preserved row_wideFrozen ∧
    Compatible semantics (keep .rebuiltBehavior) row_wideFrozen.files := by
  obtain ⟨_,_,_,_,_,built,frozen⟩ := actual_wideFrozen
  exact ⟨by decide +kernel,fun h => by have := frozen.mp h; contradiction,built.mpr rfl⟩

theorem masked_move : Preserved row_masked ∧
    report_masked.old.row.pos ≠ report_masked.replacement.row.pos :=
  ⟨actual_masked.2.2.2.2.2.2.mpr rfl,by decide +kernel⟩

theorem crossed :
    (¬ Preserved row_reorder ∧
      Compatible semantics (keep .rebuiltBehavior) row_reorder.files) ∧
    (Preserved row_changed ∧
      ¬ Compatible semantics (keep .rebuiltBehavior) row_changed.files) := by
  obtain ⟨_,_,_,_,_,a,b⟩ := actual_reorder
  obtain ⟨_,_,_,_,_,c,d⟩ := actual_changed
  rw [a,b,c,d]
  decide +kernel

/-- The supplied images remain well-formed but disagree with the
header's initializer or the selected displacement. Neither is admitted. -/
theorem mismatched :
    matchFiles client file ⟨pkg_first.header,pkg_same.elf⟩ = none ∧
    matchFiles client file ⟨pkg_first.header,⟨pkg_first.elf.app,pkg_second.elf.lib⟩⟩
      = none := by decide +kernel

#print axioms all_causes
#print axioms necessary
#print axioms crossed
#print axioms wide_status
#print axioms masked_move
#print axioms mismatched
end AbiLean.RecordTables
"""


def generate(archive: Path | None) -> str:
    releases = {}
    expected: dict[str, tuple[int, int | None, int]] = {}
    client = native.CLIENT
    if archive is None:
        for key, (off, x, y) in native.LAYOUTS.items():
            data = struct.pack("<ii", y, x) if off else struct.pack("<ii", x, y)
            leaf = bytes.fromhex("8b4704c3") if off else denial.LEAF
            releases[key] = (
                native.SOURCES[key + ".h"],
                *native.images(key, data, leaf),
            )
        expected.update({k: v[2] for k, v in native.CASES.items()})
        failures = denial.fixtures()
    else:
        for row in native.load(archive / "native"):
            client = row.client
            a, b, _ = native.CASES[row.name]
            releases[a] = (row.old, row.oldApp, row.oldLib)
            releases[b] = (row.new, row.newApp, row.newLib)
            expected[row.name] = (row.baseline, row.frozen, row.rebuilt)
        failures = denial.load(archive / "denials")
    pairs = {k: (a, b) for k, (a, b, _) in native.CASES.items()}
    for k in denial.CONTRACTS:
        releases[k] = (releases["first"][0], *failures[k])
        expected[k] = (7, None, 7)
        pairs[k] = ("first", k)
    lines = [OPEN]
    names: dict[bytes, str] = {}

    def blob(raw: bytes) -> str:
        if raw not in names:
            key = f"blob{len(names)}"
            names[raw] = key
            lines.append(f"def {key} : List UInt8 := {list(raw)}")
        return names[raw]

    lines.append(f"def client := {blob(client)}")
    lines.append(f"def file := {blob(native.dso.SONAME.encode())}")
    for key in [*native.LAYOUTS, *denial.CONTRACTS]:
        header, app, lib = releases[key]
        off, x, y = native.LAYOUTS.get(key, native.LAYOUTS["first"])
        symbol, version = denial.CONTRACTS.get(key, ("read_tag", "TAG_1.0"))
        cells = [y, x] if off else [x, y]
        data = app[native.dso.RECORD : native.dso.RECORD + 8]
        lines.extend(
            [
                f"def pkg_{key} : Release := ⟨{blob(header)},⟨{blob(app)},{blob(lib)}⟩⟩",
                f"def entry_{key} : Entry := ⟨⟨{cells},{off // 4},{x}⟩,"
                f"⟨{blob(version.encode())},{blob(symbol.encode())},{blob(data)},{off}⟩⟩",
                f"theorem hit_{key} : matchFiles client file pkg_{key} = some entry_{key} := by decide +kernel",
            ]
        )
    for key, (a, b) in pairs.items():
        old, value, new = expected[key]
        v = f"(some {value})" if value is not None else "none"
        lines.extend(
            [
                f"def row_{key} : Input := ⟨client,file,pkg_{a},pkg_{b}⟩",
                f"def report_{key} : Report := ⟨entry_{a},entry_{b}⟩",
                f"theorem checked_{key} : check row_{key} = some report_{key} := by",
                f"  simp [check,row_{key},report_{key},hit_{a}"
                + (f",hit_{b}" if a != b else "")
                + "]",
                f"theorem actual_{key} : Actual row_{key} {old} {v} {new} :=",
                f"  actual checked_{key} (by decide +kernel)",
                f"#print axioms actual_{key}",
            ]
        )
        if value != old:
            cause = key if value is None else "field"
            lines.extend(
                [
                    f"theorem evidence_{key} : Evidence row_{key} .{cause} := by",
                    f"  rw [evidence_iff,checked_{key}]",
                    "  decide +kernel",
                ]
            )
    return "\n".join([*lines, CLOSE])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(generate(args.archive), encoding="utf-8")


if __name__ == "__main__":
    main()
