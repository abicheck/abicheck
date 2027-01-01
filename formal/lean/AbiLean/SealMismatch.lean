/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealAtlas

/-!
# First difference of two visible startup histories

The client here requires the entire ordered sequence of address-free
marks to stay unchanged. Changing a winner or reaching another object
can violate this contract even if both calls and the exit still agree.
The labels describe the first observable difference only.
-/
namespace AbiLean.SealMismatch
open SealScript (Mark)
open SealAtlas (Kind encode)

inductive Cause where
  | dependency
  | version
  | missingPeer
  | missingSlot
  | peerWinner
  | slotWinner
  | extra
  deriving Repr, DecidableEq

def catalog : List Cause :=
  [.dependency,.version,.missingPeer,.missingSlot,.peerWinner,.slotWinner,.extra]

theorem size : catalog.length = 7 ∧ catalog.Nodup := by decide +kernel

theorem complete (k : Cause) : k ∈ catalog := by cases k <;> decide +kernel

def Ready : Kind → Prop
  | .single | .dual .. => True
  | _ => False

instance (k : Kind) : Decidable (Ready k) := by cases k <;> simp [Ready] <;> infer_instance

structure Difference where
  common : List Mark
  before : Mark
  after : Mark
  deriving DecidableEq, Repr

/-- A shared prefix followed immediately by two different marks.
Nothing after those two marks enters the diagnosis. -/
def First (xs ys : List Mark) (d : Difference) : Prop :=
  d.before ≠ d.after ∧ ∃ left right,
    xs = d.common ++ d.before :: left ∧ ys = d.common ++ d.after :: right

def reason : Mark → Mark → Option Cause
  | .check .app .right, .absent => some .dependency
  | .check .right .owner, .reject .left => some .version
  | .bind .peer .owner, .missing .peer
  | .bind .peer .extra, .missing .peer => some .missingPeer
  | .bind .slot .owner, .missing .slot
  | .bind .slot .extra, .missing .slot => some .missingSlot
  | .bind .peer .owner, .bind .peer .extra
  | .bind .peer .extra, .bind .peer .owner => some .peerWinner
  | .bind .slot .owner, .bind .slot .extra
  | .bind .slot .extra, .bind .slot .owner => some .slotWinner
  | .beginObject .app, .beginObject .extra
  | .beginObject .extra, .beginObject .app => some .extra
  | _,_ => none

def Witness (xs ys : List Mark) (k : Cause) : Prop :=
  ∃ d, First xs ys d ∧ reason d.before d.after = some k

/-- This function can also be used on general lists. A strict prefix
has no pair of differing heads, hence no such witness. -/
def first : List Mark → List Mark → Option Difference
  | a :: xs,b :: ys =>
    if a = b then (first xs ys).map fun d => {d with common := a :: d.common}
    else some ⟨[],a,b⟩
  | _,_ => none

def diagnose (xs ys : List Mark) : Option Cause := do
  let d ← first xs ys
  reason d.before d.after

variable {xs ys : List Mark} {d e : Difference} {k l : Cause} {old new : Kind}

theorem first_iff : first xs ys = some d ↔ First xs ys d := by
  constructor
  · induction xs generalizing ys d with
    | nil => simp [first]
    | cons a xs ih =>
      cases ys with
      | nil => simp [first]
      | cons b ys =>
        rw [first]
        split
        · rename_i eq
          subst b
          intro hit
          obtain ⟨v,scan,rfl⟩ := Option.map_eq_some.mp hit
          obtain ⟨ne,u,w,rfl,rfl⟩ := ih scan
          exact ⟨ne,u,w,rfl,rfl⟩
        · rename_i ne
          intro hit
          cases hit
          exact ⟨ne,xs,ys,rfl,rfl⟩
  · rcases d with ⟨common,a,b⟩
    rintro ⟨ne,u,w,rfl,rfl⟩
    change a ≠ b at ne
    dsimp only
    induction common with
    | nil => simp [first,ne]
    | cons m ms ih => rw [List.cons_append,List.cons_append,first,if_pos rfl,ih]; rfl

theorem First.unique (p : First xs ys d) (q : First xs ys e) : d = e :=
  Option.some.inj ((first_iff.mpr p).symm.trans (first_iff.mpr q))

theorem First.ne (h : First xs ys d) : xs ≠ ys := by
  obtain ⟨diff,left,right,rfl,rfl⟩ := h
  exact fun eq => diff (List.cons.inj (List.append_cancel_left eq)).1

theorem witness_iff : diagnose xs ys = some k ↔ Witness xs ys k := by
  simp only [diagnose,bind,Option.bind_eq_some,first_iff,Witness]

theorem unique (a : Witness xs ys k) (b : Witness xs ys l) : k = l :=
  Option.some.inj ((witness_iff.mpr a).symm.trans (witness_iff.mpr b))

theorem Witness.ne (a : Witness xs ys k) : xs ≠ ys :=
  let ⟨_,diff,_⟩ := a
  diff.ne

set_option maxHeartbeats 1500000 in
/-- This finite check also excludes the strict-prefix case for all
different encoded histories with a successful old startup. -/
private theorem checked :
    ∀ a ∈ SealAtlas.catalog, Ready a → ∀ b ∈ SealAtlas.catalog, a ≠ b →
      (diagnose (encode a) (encode b)).isSome = true := by decide +kernel

theorem loss (good : Ready old) :
    encode old ≠ encode new ↔
      ∃ k ∈ catalog, Witness (encode old) (encode new) k ∧
        ∀ l, Witness (encode old) (encode new) l → k = l := by
  constructor
  · intro changed
    have ne := fun h : old = new => changed (congrArg encode h)
    have found := checked old (SealAtlas.complete old) good new (SealAtlas.complete new) ne
    obtain ⟨k,hit⟩ := Option.isSome_iff_exists.mp found
    have one := witness_iff.mp hit
    exact ⟨k,complete k,one,fun _ => unique one⟩
  · rintro ⟨_,_,hit,_⟩
    exact hit.ne

def exampleKind : Cause → Kind
  | .dependency => .absent
  | .version => .version
  | .missingPeer => .peer
  | .missingSlot => .slot false
  | .peerWinner => .dual false true
  | .slotWinner => .dual true false
  | .extra => .dual false false

theorem attain (k : Cause) :
    Witness (encode .single) (encode (exampleKind k)) k := by
  apply witness_iff.mp
  cases k <;> decide +kernel

theorem realized : ∀ k ∈ catalog, ∃ new ∈ SealAtlas.catalog,
    Witness (encode .single) (encode new) k :=
  fun k _ => ⟨exampleKind k,SealAtlas.complete _,attain k⟩

/-- A changed winner is observed before a later refusal. -/
theorem early_winner :
    Witness (encode .single) (encode (.slot true)) .peerWinner ∧
    ¬ Witness (encode .single) (encode (.slot true)) .missingSlot := by
  rw [← witness_iff,← witness_iff]
  decide +kernel

end AbiLean.SealMismatch
