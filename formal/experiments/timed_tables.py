# SPDX-License-Identifier: Apache-2.0
"""Generate a Lean certificate for two PIC readers and all recorded schedules.

python -B -m formal.experiments.timed_tables NATIVE --out /tmp/TimedTables.lean
cd formal/lean && lake env lean -j1 -s 131072 /tmp/TimedTables.lean

Python checks archive digests and byte equality across four compiler/language
groups before sharing literals. The kernel computes both reader outcomes and
the data words from all seven complete ELF files, then checks each distinct
raw event transcript. The native capture, its association to these inputs and
the glibc diagnostic logs remain external evidence. No ELF is executed here.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .graph_witness import literals, verified_bytes
from .phase_compare import unique
from .timed_native import CASES, SHA256, require

BUILDS = ("gcc/c17", "gcc/c++17", "clang/c17", "clang/c++17")
IMAGES = {
    "left": "left",
    "right": "right",
    "old": "old",
    "new": "fresh",
    "peer": "peer",
    "slot": "slot",
    "version": "wrong",
}

HEADER = """\
/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageBinary
import AbiLean.TimedSnapshot
import AbiLean.TimedTransfer

/- The seven full ELF literals and 24 byte-identical transcripts are shared
across GCC and Clang in C17 and C++17. Archive association, native capture
and glibc's diagnostics remain external. -/
namespace AbiLean.TimedTables
open GnuImage (Raw)
open TimedSession (Key Info summary Certified accept raw_iff)
set_option maxHeartbeats 18000000
set_option maxRecDepth 50000
"""

TABLES = """\
def images : Key → Raw
  | .old => old
  | .fresh => fresh
  | .peer => peer
  | .slot => slot
  | .wrong => wrong

/-- The last two fields are the words in the file. Both missing-symbol
variants point twice at the first word. -/
def catalog : Key → Info
  | .old => ⟨.ready,.ready,12288,7,11⟩
  | .fresh => ⟨.ready,.ready,12288,6,27⟩
  | .peer => ⟨.ready,.symbol,12284,7,11⟩
  | .slot => ⟨.symbol,.ready,12284,7,11⟩
  | .wrong => ⟨.version,.version,12284,7,11⟩

def keys : List Key := [.old,.fresh,.peer,.slot,.wrong]

/-- Share the list suffix across all four kernel lookups. -/
private def word (o : Raw) (i : Nat) :=
  let t := GnuImage.suffix o i
  DsoLoad.littleEndian [t[0]?.getD 0,t[1]?.getD 0,t[2]?.getD 0,t[3]?.getD 0]

private theorem word_eq (o : Raw) (i : Nat) : TimedSession.word o i = word o i := by
  simp [TimedSession.word,word,GnuImage.suffix_eq,Array.getElem?_eq_getElem?_toList,
    List.getElem?_drop]

private def fast (l r o : Raw) : Option Info :=
  if o.size = 13088 then (TimedLookup.parse l r o).map fun i =>
    ⟨TimedLookup.lookup i false,TimedLookup.lookup i true,i.d.q,word o 8188,word o 8192⟩
  else none

private theorem fast_eq (l r o : Raw) : summary l r o = fast l r o := by
  simp only [summary,TimedSession.info,word_eq,fast]

private theorem computed :
    ∀ k ∈ keys, fast left right (images k) = some (catalog k) := by
  decide +kernel

theorem all : ∀ k, summary left right (images k) = some (catalog k) := by
  intro k
  rw [fast_eq]
  exact computed k (by cases k <;> simp [keys])

private theorem outside_words :
    old.toList.take 8188 = fresh.toList.take 8188 ∧
    old.toList.drop 8196 = fresh.toList.drop 8196 := by decide +kernel

theorem agree (j : Nat) (outside : j < 8188 ∨ 8196 ≤ j) : old[j]? = fresh[j]? := by
  rw [Array.getElem?_eq_getElem?_toList,Array.getElem?_eq_getElem?_toList]
  rcases outside with early | late
  · have eq := congrArg (fun xs => xs[j]?) outside_words.1
    simpa only [List.getElem?_take_of_lt early] using eq
  · have eq := congrArg (fun xs => xs[j - 8196]?) outside_words.2
    simpa only [List.getElem?_drop,Nat.add_sub_of_le late] using eq

theorem pinned (k : TimedContract.Cause) :
    ∃ side key n, TimedContract.Witness left right (TimedContract.replace images key)
      TimedSession.start (TimedContract.baselineRows side) n k :=
  TimedContract.sharp all k
"""

PROOFS = """\
theorem distinct : logs.length = 24 ∧ logs.Nodup := by decide +kernel

theorem schedules : ∀ log ∈ logs, accept catalog log = true := by decide +kernel

theorem checked : ∀ log ∈ logs, Certified left right images log := by
  intro log mem
  exact (raw_iff all).mp (schedules log mem)

theorem executed : ∀ log ∈ logs, TimedTransfer.Executed left right images log :=
  fun log mem => TimedTransfer.certified_iff.mp (checked log mem)

theorem observed : ∀ k : TimedContract.Cause, ∃ log ∈ logs, TimedObserved.Seen left right images k log :=
  TimedObserved.covered checked (by decide +kernel)

theorem edits : ∀ log ∈ logs, TimedSnapshot.validEdits log = true := by decide +kernel

theorem rechecked : ∀ log ∈ logs, TimedSnapshot.Rechecked left right images log :=
  fun log mem => TimedSnapshot.recheck all rfl rfl agree (checked log mem) (edits log mem)

/-- A publication does not redirect a live user. The two private pages
do not behave like a single snapshot. Refusals and final closes matter. -/
theorem rejects :
    accept catalog "publish old\\nopen a ok\\npublish new\\nopen b ok\\nread b 27\\nclose b\\nclose a\\n" = false ∧
    accept catalog "publish old\\nopen a ok\\nwrite 6 27\\nread a 6\\nclose a\\n" = false ∧
    accept catalog "publish old\\nopen b ok\\nwrite 6 27\\nread b 11\\nclose b\\n" = false ∧
    accept catalog "publish version\\nopen a ok\\nclose a\\n" = false ∧
    accept catalog "publish old\\nopen a ok\\n" = false ∧
    accept catalog "publish old\\nopen a ok\\nclose a" = false := by decide +kernel

theorem seven :
    (TimedBasis.required catalog).length = 7 ∧ TimedBasis.covers catalog logs = true := by
  decide +kernel

/-- Every alternative provider family admitted by both readers, including
ones outside the archive. Replaying these prefixes is a complete criterion
for preservation of all finite successful command sequences. -/
theorem all_schedules {gs : TimedSession.Images} {b : TimedSession.Catalog}
    (new : TimedContract.Summarizes left right gs b) :
    TimedSuite.Preserves left right images gs ↔ TimedBasis.Replays left right gs logs :=
  TimedBasis.exact_iff all new checked seven.2

/-- The first ten probes can all pass while the write probe fails.
The baseline lacks A at the writable key. Its successful B call reads
the lower word. A candidate can restore A and point B at the upper word,
initially equal to the lower one. -/
def twin : Raw := ⟨old.toList.set 8192 7⟩
def changed : TimedSession.Images := fun k => if k = .old then twin else images k
def paired : TimedSession.Catalog := fun k =>
  if k = .old then ⟨.ready,.ready,12288,7,7⟩ else catalog k
def first := TimedContract.replace images .slot
def single := TimedContract.replace catalog .slot

theorem paired_ok : TimedContract.Summarizes left right changed paired := by
  intro k
  by_cases h : k = .old
  · subst k
    rw [fast_eq]
    change fast left right twin = some ⟨.ready,.ready,12288,7,7⟩
    decide +kernel
  · simpa [changed,paired,h] using all k

theorem single_ok : TimedContract.Summarizes left right first single :=
  TimedContract.replace_ok all .slot

theorem cold_insufficient :
    (TimedSuite.suite.take 10).all (TimedSuite.check single paired) = true ∧
    ¬ TimedSuite.Preserves left right first changed ∧
    TimedContract.compare single paired [.publish .old,.write 6 27,.openReader true,
      .read true,.close true] = some (.loss 3 (.word true)) := by
  rw [← TimedSuite.complete_iff single_ok paired_ok]
  decide +kernel

def plain : String := "publish old\\nopen b ok\\nread b 7\\nclose b\\n"
def lower : String := "publish old\\nwrite 6 27\\nopen b ok\\nread b 6\\nclose b\\n"
def upper : String := "publish old\\nwrite 6 27\\nopen b ok\\nread b 27\\nclose b\\n"

theorem contrast :
    TimedTransfer.Executed left right first plain ∧
    TimedTransfer.Executed left right changed plain ∧
    TimedTransfer.Executed left right first lower ∧
    TimedTransfer.Executed left right changed upper := by
  simp only [← TimedTransfer.certified_iff, ← raw_iff single_ok, ← raw_iff paired_ok]
  decide +kernel

theorem all_clients {gs : TimedSession.Images} {b : TimedSession.Catalog}
    (new : TimedContract.Summarizes left right gs b) :
    TimedClient.Includes left right images gs ↔ TimedBasis.Replays left right gs logs :=
  TimedClient.replay_iff all new checked seven.2

open CoverageTimed (raw model domain extract demand)
open CoverageTransfer (Compatible Side LocalWitness)

def providers : CoverageTimed.Families
  | .old => images
  | .replacement => TimedContract.replace images .fresh

def tables : CoverageTimed.Tables
  | .old => catalog
  | .replacement => TimedContract.replace catalog .fresh

theorem extracted : extract left right providers tables := by
  intro d
  cases d
  · exact all
  · exact TimedContract.replace_ok all .fresh

theorem admitted : domain left right providers :=
  CoverageTimed.input_iff.mpr ⟨tables,extracted⟩

/-- All previously possible opens remain available. However, the
unmodified client's exact-value contract has a local counterexample. -/
theorem separates :
    Compatible (raw left right) (demand .binary) providers ∧
    ¬ Compatible (raw left right) (demand .frozenBehavior) providers ∧
    ∃ t n k, LocalWitness model (demand .frozenBehavior) providers tables
      .frozenBehavior .preserve t n k := by
  have opened := (CoverageTimed.binary extracted).mpr (by decide +kernel)
  have changed : ¬ Compatible (raw left right) (demand .frozenBehavior) providers := by
    rw [CoverageTimed.suite extracted]
    decide +kernel
  exact ⟨opened,changed,(CoverageTimed.complete admitted extracted _).mp changed⟩

#print axioms admitted
#print axioms separates
#print axioms all_clients
#print axioms cold_insufficient
#print axioms contrast
#print axioms seven
#print axioms all_schedules
#print axioms observed
#print axioms edits
#print axioms rechecked
#print axioms rejects
#print axioms all
#print axioms agree
#print axioms pinned
#print axioms distinct
#print axioms schedules
#print axioms checked
#print axioms executed
end AbiLean.TimedTables
"""


def read(root: Path) -> tuple[dict[str, bytes], dict[str, bytes]]:
    receipt = json.loads((root / "receipt.json").read_bytes(), object_pairs_hook=unique)
    require(receipt["images_sha256"] == SHA256, "unexpected set of ELF files")
    require(receipt["cases"] == CASES and len(CASES) == 24, "unexpected schedules")
    require(receipt["builds"].keys() == set(BUILDS), "incomplete build matrix")
    images: dict[str, bytes] = {}
    logs: dict[str, bytes] = {}
    for build in BUILDS:
        folder = root / build
        cases = receipt["builds"][build]["cases"]
        require(cases.keys() == CASES.keys(), build)
        for stem in IMAGES:
            data = verified_bytes(folder / "inputs" / f"{stem}.so", SHA256[stem])
            require(images.setdefault(stem, data) == data, (build, stem))
            if stem not in ("left", "right"):
                require(len(data) == 13088, (build, stem, len(data)))
        for name, actions in CASES.items():
            record = cases[name]
            data = verified_bytes(folder / name / "events.log", record["events_sha256"])
            verified_bytes(folder / name / "loader.log", record["loader_sha256"])
            require(data == ("\n".join(actions) + "\n").encode("ascii"), (build, name))
            require(logs.setdefault(name, data) == data, (build, name))
    require(len(set(images.values())) == 7, "duplicate ELF files")
    require(len(set(logs.values())) == 24, "duplicate schedules")
    return images, logs


def generate(root: Path) -> str:
    images, logs = read(root)
    arrays = literals({images[stem]: name for stem, name in IMAGES.items()})
    strings = [
        f"def {name} : String := {json.dumps(data.decode('ascii'))}"
        for name, data in logs.items()
    ]
    log_list = "def logs : List String := [\n  " + ",\n  ".join(logs) + "]"
    return "\n\n".join(
        [HEADER.rstrip(), arrays, TABLES.rstrip(), *strings, log_list, PROOFS]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.write_text(generate(args.native), encoding="utf-8")


if __name__ == "__main__":
    main()
