/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordBuild
import AbiLean.RecordContexts

/-! Local losses for a fixed frozen caller, versus a guarantee for
all initial contents of that caller's record. Both builds independently
resolve the same requested library, so a missing file cannot occur. -/
namespace AbiLean.RecordLoss
open RecordBuild
open DsoCompleteness (Holds)
open RecordContexts (Valid full status marker)

def Available (x : Input) :=
  ∃ n, Holds x.old.elf.app x.file x.replacement.elf.lib n

def Preserved (x : Input) :=
  ∀ n, Holds x.old.elf.app x.file x.old.elf.lib n →
    Holds x.old.elf.app x.file x.replacement.elf.lib n

inductive Cause where
  | version
  | symbol
  | field
  deriving Repr, DecidableEq

def catalog : List Cause := [.version,.symbol,.field]

/-- An offset change alone does not suffice. The different position
must contain a different integer in the customer's old record. -/
def Local (r : Report) : Cause → Prop
  | .version => r.old.link.version ≠ r.replacement.link.version
  | .symbol => r.old.link.version = r.replacement.link.version ∧
      r.old.link.symbol ≠ r.replacement.link.symbol
  | .field => r.old.link.version = r.replacement.link.version ∧
      r.old.link.symbol = r.replacement.link.symbol ∧
      r.old.row.pos ≠ r.replacement.row.pos ∧
      ∃ n, r.old.row.cells[r.replacement.row.pos]? = some n ∧ n ≠ r.old.row.value

def diagnose (r : Report) : Option Cause :=
  if r.old.link.version ≠ r.replacement.link.version then some .version
  else if r.old.link.symbol ≠ r.replacement.link.symbol then some .symbol
  else if r.old.row.cells[r.replacement.row.pos]? ≠ some r.old.row.value
    then some .field else none

def Evidence (x : Input) (c : Cause) := ∃ r, Checks x r ∧ Local r c

variable {x : Input} {r : Report} {c d : Cause}

theorem available (ok : Checks x r) : Available x ↔
    r.old.link.version = r.replacement.link.version ∧
    r.old.link.symbol = r.replacement.link.symbol :=
  RecordLink.runs_iff ok.1.link ok.2.link

theorem preserved (ok : Checks x r) : Preserved x ↔
    r.old.link.version = r.replacement.link.version ∧
    r.old.link.symbol = r.replacement.link.symbol ∧
    r.old.row.cells[r.replacement.row.pos]? = some r.old.row.value := by
  rw [← ok.returned]
  constructor
  · intro all
    exact all _ ((ok.1.execution _).mpr rfl)
  · intro hit n before
    rw [← (ok.1.execution n).mp before]
    exact hit

theorem changed (ok : Checks x r) :
    r.old.row.cells[r.replacement.row.pos]? ≠ some r.old.row.value ↔
    r.old.row.pos ≠ r.replacement.row.pos ∧
      ∃ n, r.old.row.cells[r.replacement.row.pos]? = some n ∧ n ≠ r.old.row.value := by
  constructor
  · intro ne
    have lt : r.replacement.row.pos < r.old.row.cells.length :=
      ok.1.sizes.1.symm ▸ ok.2.sizes.2
    have got := List.getElem?_eq_getElem lt
    exact ⟨fun eq => ne (eq ▸ ok.1.source.selects),_,got,
      fun eq => ne (got.trans (congrArg some eq))⟩
  · rintro ⟨_,_,hit,ne⟩ eq
    exact ne (Option.some.inj (hit.symm.trans eq))

theorem local_iff (ok : Checks x r) : diagnose r = some c ↔ Local r c := by
  by_cases v : r.old.link.version = r.replacement.link.version
  · by_cases s : r.old.link.symbol = r.replacement.link.symbol
    · cases c <;> simp [diagnose,Local,v,s,changed ok]
    · cases c <;> simp [diagnose,Local,v,s]
  · cases c <;> simp [diagnose,Local,v]

theorem compatible (ok : Checks x r) : diagnose r = none ↔ Preserved x := by
  rw [preserved ok]
  by_cases v : r.old.link.version = r.replacement.link.version
  · by_cases s : r.old.link.symbol = r.replacement.link.symbol <;> simp [diagnose,v,s]
  · simp [diagnose,v]

theorem evidence_iff : Evidence x c ↔ (check x).bind diagnose = some c := by
  constructor
  · rintro ⟨r,ok,cause⟩
    rw [check_iff.mpr ok]
    exact (local_iff ok).mpr cause
  · intro hit
    obtain ⟨r,test,loss⟩ := Option.bind_eq_some.mp hit
    exact ⟨r,check_iff.mp test,(local_iff (check_iff.mp test)).mp loss⟩

theorem unique (a : Evidence x c) (b : Evidence x d) : c = d :=
  Option.some.inj ((evidence_iff.mp a).symm.trans (evidence_iff.mp b))

theorem complete (dom : Domain x) :
    ¬ Preserved x ↔ ∃ c ∈ catalog, Evidence x c := by
  obtain ⟨r,ok⟩ := dom
  rw [← compatible ok,← Ne,Option.ne_none_iff_exists']
  simp only [evidence_iff,check_iff.mpr ok,Option.bind]
  exact ⟨fun ⟨k,h⟩ => ⟨k,by cases k <;> simp [catalog],h⟩,
    fun ⟨k,_,h⟩ => ⟨k,h⟩⟩

theorem unavailable (dom : Domain x) :
    ¬ Available x ↔ Evidence x .version ∨ Evidence x .symbol := by
  obtain ⟨r,ok⟩ := dom
  simp only [available ok,evidence_iff,check_iff.mpr ok,Option.bind,local_iff ok,Local]
  by_cases v : r.old.link.version = r.replacement.link.version <;> simp [v]

/-- When all initializers are allowed, a changed offset cannot be
masked. One distinguishing initialization exists even for exit status. -/
theorem contexts (ok : Checks x r) :
    (r.old.row.pos = r.replacement.row.pos ↔
      ∀ xs, Valid 2 xs → full r.old.row.pos xs = full r.replacement.row.pos xs) ∧
    (r.old.row.pos = r.replacement.row.pos ↔
      ∀ xs, Valid 2 xs → status r.old.row.pos xs = status r.replacement.row.pos xs) ∧
    (r.old.row.pos = r.replacement.row.pos ↔
      let m := marker 2 r.old.row.pos
      status r.old.row.pos m = status r.replacement.row.pos m) := by
  have i := ok.1.sizes.2
  have j := ok.2.sizes.2
  exact ⟨RecordContexts.full_context_iff i j, RecordContexts.status_context_iff i j,
    RecordContexts.fixed i j⟩

theorem same_layout (ok : Checks x r) (same : r.old.row.pos = r.replacement.row.pos) :
    Preserved x ↔ Available x := by
  rw [preserved ok,available ok,← same,ok.1.source.selects]
  simp

/-- A successful replacement at a moved position is possible precisely
when the old record has equal values at both positions. -/
theorem masked (ok : Checks x r) (bound : Available x)
    (moved : r.old.row.pos ≠ r.replacement.row.pos) :
    Preserved x ↔ ∃ n, r.old.row.cells = [n,n] := by
  obtain ⟨v,f⟩ := (available ok).mp bound
  rw [preserved ok,and_iff_right v,and_iff_right f]
  have value := ok.1.source.selects
  have len := ok.1.sizes.1
  have i := ok.1.sizes.2
  have j := ok.2.sizes.2
  generalize r.old.row.cells = xs at value len ⊢
  match xs with
  | [a,b] =>
    have ways : (r.old.row.pos = 0 ∧ r.replacement.row.pos = 1) ∨
        (r.old.row.pos = 1 ∧ r.replacement.row.pos = 0) := by omega
    rcases ways with ⟨h,k⟩ | ⟨h,k⟩ <;> simp [h,k] at value ⊢ <;> rw [← value] <;> simp [eq_comm]
  | [] | [_] | _ :: _ :: _ :: _ => simp at len

end AbiLean.RecordLoss
