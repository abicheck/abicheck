/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportPolicy

/-!
# A finite diagnosis with a local witness for every loss

Version admission precedes name lookup, then storage safety. Moving
the selected member alone is not a value loss. A changed initializer
at an unchanged position can be one. Different axes can fail together.
-/
namespace AbiLean.ExportLoss
open ExportBuild ExportPolicy CoverageContract CoverageTransfer

inductive Cause where
  | version | symbol | shrink | displaced | initializer | rebuilt
  deriving DecidableEq, Repr

def catalog : List Cause := [.version,.symbol,.shrink,.displaced,.initializer,.rebuilt]

theorem listed (c : Cause) : c ∈ catalog := by cases c <;> simp [catalog]

def diagnose (r : Report) (a : Axis) : Option Cause :=
  let s := r.old.row
  let t := r.replacement.row
  if a = .source then none
  else if a = .rebuiltBehavior then
    if s.value = t.value then none else some .rebuilt
  else if r.old.head.need.version ≠ r.replacement.body.offer.version then some .version
  else if r.old.head.need.name ≠ r.replacement.body.offer.name then some .symbol
  else if s.pos ≥ t.cells.length then some .shrink
  else if a = .binary ∨ t.cells[s.pos]? = some s.value then none
  else if s.pos = t.pos then some .initializer else some .displaced

def Evidence (r : Report) (a : Axis) (c : Cause) : Prop :=
  let s := r.old.row
  let t := r.replacement.row
  let ver := r.old.head.need.version = r.replacement.body.offer.version
  let key := r.old.head.need.name = r.replacement.body.offer.name
  let usesOld := a = .binary ∨ a = .frozenBehavior
  let changed := a = .frozenBehavior ∧ ver ∧ key ∧ s.pos < t.cells.length ∧
    t.cells[s.pos]? ≠ some s.value
  match c with
  | .version => usesOld ∧ ¬ver
  | .symbol => usesOld ∧ ver ∧ ¬key
  | .shrink => usesOld ∧ ver ∧ key ∧ t.cells.length ≤ s.pos
  | .displaced => changed ∧ s.pos ≠ t.pos
  | .initializer => changed ∧ s.pos = t.pos
  | .rebuilt => a = .rebuiltBehavior ∧ s.value ≠ t.value

def Witness (x : Input) (a : Axis) (c : Cause) := ∃ r, Checks x r ∧ Evidence r a c

variable {x : Input} {r : Report} {a : Axis} {c : Cause}

set_option maxHeartbeats 1000000 in
theorem diagnose_iff : diagnose r a = some c ↔ Evidence r a c := by
  cases a <;> cases c <;>
    simp [diagnose,Evidence,ge_iff_le] <;> (repeat' first | split | simp_all [Nat.not_le] | (intro lt; exfalso; omega))

theorem witness_iff (ok : Checks x r) : Witness x a c ↔ diagnose r a = some c := by
  rw [diagnose_iff]
  constructor
  · rintro ⟨s,checked,proof⟩
    cases Option.some.inj ((check_iff.mpr ok).symm.trans (check_iff.mpr checked))
    exact proof
  · exact fun proof => ⟨_,ok,proof⟩

theorem unique (dom : Domain x) {b : Cause} (u : Witness x a b) (v : Witness x a c) : b = c := by
  obtain ⟨_,ok⟩ := dom
  exact Option.some.inj (((witness_iff ok).mp u).symm.trans ((witness_iff ok).mp v))

theorem none_iff (ok : Checks x r) :
    diagnose r a = none ↔ raw x a .replacement (required r a) := by
  rw [agreement ok]
  cases a with
  | source => simp [diagnose,predicted,required]
  | binary =>
    simp [diagnose,predicted,entry,required,Matches,ge_iff_le]
    repeat' first | split | simp_all [Nat.not_le]
  | rebuiltBehavior =>
    simp [diagnose,predicted,entry,required]
    have := ok.1.source.fits.1
    have := ok.2.source.fits.1
    omega
  | frozenBehavior =>
    have conv : Int.ofNat r.old.row.value.toNat = r.old.row.value :=
      Int.toNat_of_nonneg ok.1.source.fits.1
    have inside : r.replacement.row.cells[r.old.row.pos]? = some r.old.row.value →
        r.old.row.pos < r.replacement.row.cells.length :=
      fun h => (List.getElem?_eq_some_iff.mp h).choose
    simp only [predicted,entry,required,Matches,conv]
    simp [diagnose,ge_iff_le]
    repeat' first | split | simp_all [Nat.not_le] | (intro h; exact (Nat.not_lt_of_ge (by assumption)) (inside h))

theorem local_iff (ok : Checks x r) :
    ¬ raw x a .replacement (required r a) ↔ ∃ c ∈ catalog, Witness x a c := by
  simp only [← none_iff ok,witness_iff ok]
  cases diagnose r a with
  | none => simp
  | some c => exact iff_of_true (by simp) ⟨c,listed c,rfl⟩

theorem complete (dom : Domain x) (p : Policy Input) :
    ¬ Compatible semantics p x ↔
      ∃ a d, p x a d ∧ ∃ c ∈ catalog, Witness x a c := by
  obtain ⟨r,ok⟩ := dom
  constructor
  · intro ne
    obtain ⟨a,h⟩ := Classical.not_forall.mp ne
    obtain ⟨d,h⟩ := Classical.not_forall.mp h
    obtain ⟨on,miss⟩ := Classical.not_imp.mp h
    exact ⟨a,d,on,(local_iff ok).mp (fun hit => miss ((inclusion ok d).mpr hit))⟩
  · rintro ⟨a,d,on,w⟩ yes
    exact (local_iff ok).mpr w ((inclusion ok d).mp (yes a d on))

end AbiLean.ExportLoss
