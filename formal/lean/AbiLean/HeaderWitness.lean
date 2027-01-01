/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderContract

/-!
# Unique first failing selection in the actual client

The root is position 0. Field selection starts at 1. Integer conversion
or a changed value is observed just beyond the last field selection.
-/
namespace AbiLean.HeaderWitness
open SourceProjection HeaderRaw

structure Site where
  index : Nat
  cause : Mechanism
  deriving DecidableEq, Repr

inductive At (n : Int) : Nat → Value → List String → Site → Prop
  | changed {i j} (ne : i ≠ n) : At n j (.integer i) [] ⟨j,.changedInteger⟩
  | aggregate {fs j} : At n j (.record fs) [] ⟨j,.nonInteger⟩
  | scalar {i f fs j} : At n j (.integer i) (f :: fs) ⟨j,.nonRecord⟩
  | absent {e f fs j} (h : Missing e f) : At n j (.record e) (f :: fs) ⟨j,.missingField⟩
  | step {e f d fs j w} (bound : Binds e f d) (rest : At n (j+1) d.2 fs w) :
      At n j (.record e) (f :: fs) w

inductive Witness (e : Env) (u : Use) (n : Int) : Site → Prop
  | missing (gone : Missing e u.name) : Witness e u n ⟨0,.missingName⟩
  | bound {d w} (b : Binds e u.name d) (fault : At n 1 d.2 u.fields w) : Witness e u n w

def find (n : Int) (j : Nat) (v : Value) (fields : List String) : Option Site :=
  match fields,v with
  | [],.integer i => if i = n then none else some ⟨j,.changedInteger⟩
  | [],.record _ => some ⟨j,.nonInteger⟩
  | _ :: _,.integer _ => some ⟨j,.nonRecord⟩
  | f :: fs,.record e =>
    match lookup e f with
    | none => some ⟨j,.missingField⟩
    | some d => find n (j+1) d.2 fs

def why (e : Env) (u : Use) (n : Int) : Option Site :=
  match lookup e u.name with
  | none => some ⟨0,.missingName⟩
  | some d => find n 1 d.2 u.fields

variable {e : Env} {u : Use} {v : Value} {fs : List String} {n : Int} {m : Mechanism}
  {j : Nat} {w : Site}

theorem At.found (h : At n j v fs w) : find n j v fs = some w := by
  induction h with
  | changed ne => simp [find,ne]
  | aggregate | scalar => rfl
  | absent h => simp [find,(lookup_none _ _).mpr h]
  | step bound _ ih => simpa [find,(lookup_some ..).mpr bound] using ih

theorem find_iff : find n j v fs = some w ↔ At n j v fs w := by
  refine ⟨?_,At.found⟩
  induction fs generalizing j v with
  | nil =>
    cases v with
    | integer i =>
      by_cases h : i = n
      · simp [find,h]
      · simp [find,h]; rintro rfl; exact .changed h
    | record => intro h; cases h; exact .aggregate
  | cons f fs ih =>
    cases v with
    | integer => intro h; cases h; exact .scalar
    | record e =>
      rw [find]
      cases h : lookup e f with
      | none => intro eq; cases eq; exact .absent ((lookup_none ..).mp h)
      | some d => exact fun eq => .step ((lookup_some ..).mp h) (ih eq)

theorem why_iff : why e u n = some w ↔ Witness e u n w := by
  constructor
  · rw [why]
    cases h : lookup e u.name with
    | none => intro eq; cases eq; exact .missing ((lookup_none ..).mp h)
    | some d => exact fun eq => .bound ((lookup_some ..).mp h) (find_iff.mp eq)
  · intro h
    cases h with
    | missing gone => simp [why,(lookup_none ..).mpr gone]
    | bound b a => simp [why,(lookup_some ..).mpr b,a.found]

theorem At.whereAt (a : At n j v fs w) :
    j ≤ w.index ∧ w.index ≤ j + fs.length ∧ Fault n v fs w.cause := by
  induction a with
  | changed h => exact ⟨Nat.le_refl _,Nat.le_refl _,.changed h⟩
  | aggregate => exact ⟨Nat.le_refl _,Nat.le_refl _,.aggregate⟩
  | scalar => exact ⟨Nat.le_refl _,Nat.le_add_right _ _,.scalar⟩
  | absent h => exact ⟨Nat.le_refl _,Nat.le_add_right _ _,.absent h⟩
  | step b _ ih =>
    rw [List.length_cons]
    exact ⟨by omega,by omega,.step b ih.2.2⟩

theorem position (fault : Fault n v fs m) (index : Nat) :
    ∃ i, At n index v fs ⟨i,m⟩ := by
  induction fault generalizing index with
  | changed h => exact ⟨_,.changed h⟩
  | aggregate => exact ⟨_,.aggregate⟩
  | scalar => exact ⟨_,.scalar⟩
  | absent h => exact ⟨_,.absent h⟩
  | step h _ ih =>
    obtain ⟨_,ok⟩ := ih (index+1)
    exact ⟨_,.step h ok⟩

theorem Witness.sound (h : Witness e u n w) :
    w.index ≤ u.fields.length + 1 ∧ Explains e u n w.cause := by
  cases h with
  | missing gone => exact ⟨Nat.zero_le _,.inl ⟨gone,rfl⟩⟩
  | bound b a => exact ⟨by simpa [Nat.add_comm] using a.whereAt.2.1,.inr ⟨_,b,a.whereAt.2.2⟩⟩

theorem Witness.unique {z} (h : Witness e u n w) (g : Witness e u n z) : w = z :=
  Option.some.inj ((why_iff.mpr h).symm.trans (why_iff.mpr g))

theorem located_iff : Explains e u n m ↔ ∃ i, Witness e u n ⟨i,m⟩ := by
  constructor
  · rintro (⟨absent,rfl⟩ | ⟨d,bound,fault⟩)
    · exact ⟨_,.missing absent⟩
    · obtain ⟨_,a⟩ := position fault 1
      exact ⟨_,.bound bound a⟩
  · rintro ⟨_,h⟩
    exact h.sound.2

theorem changed_iff :
    ¬ Returns e u n ↔ ∃ w, Witness e u n w ∧ ∀ z, Witness e u n z → z = w := by
  constructor
  · intro no
    obtain ⟨m,_,h⟩ := (read_mismatch_iff e u n).mp fun hit => no (returns_iff.mpr hit)
    obtain ⟨i,w⟩ := located_iff.mp h
    exact ⟨_,w,fun _ other => other.unique w⟩
  · rintro ⟨_,w,_⟩ hit
    exact w.sound.2.sound.1 (returns_iff.mp hit)

theorem kept_iff : why e u n = none ↔ Returns e u n := by
  constructor
  · intro miss
    exact Classical.byContradiction fun bad => by
      obtain ⟨_,w,_⟩ := changed_iff.mp bad
      rw [why_iff.mpr w] at miss
      contradiction
  · intro kept
    cases h : why e u n with
    | none => rfl
    | some w => exact ((why_iff.mp h).sound.2.sound.1 (returns_iff.mp kept)).elim

end AbiLean.HeaderWitness
