/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayWalk
import AbiLean.NeededMachine

/-!
# Two ordered calls into a relay graph

Only a returning first call transfers control to the second call site.
The observation retains the first word if the second call runs forever.
Words are supplied by the leaf semantics. There is no register truncation
in this graph layer, except when projecting to the caller's exit byte.
-/
namespace AbiLean.RelayCalls
open RelayWalk

inductive Result where
  | cycleFirst
  | cycleSecond (x : Nat)
  | returned (x y : Nat)
  deriving DecidableEq, Repr

def Result.exitCode : Result → Option Nat
  | .returned x y => some (NeededMachine.result x y % 256)
  | _ => none

variable {α : Type}

def calls [DecidableEq α] (nodes : List α) (step : α → Option (Edge α Nat)) (a b : α) :
    Option Result := do
  match ← walk nodes step a with
  | .diverges => return .cycleFirst
  | .done x =>
    match ← walk nodes step b with
    | .diverges => return .cycleSecond x
    | .done y => return .returned x y

inductive Observed (step : α → Option (Edge α Nat)) (a b : α) : Result → Prop where
  | cycleFirst (first : Infinite step a) : Observed step a b .cycleFirst
  | cycleSecond {x} (first : Terminates step a x) (second : Infinite step b) :
      Observed step a b (.cycleSecond x)
  | returned {x y} (first : Terminates step a x) (second : Terminates step b y) :
      Observed step a b (.returned x y)

variable {nodes : List α} {step : α → Option (Edge α Nat)} {a b : α} {r s : Result} {x y : Nat}

theorem calls_sound [DecidableEq α] (ok : calls nodes step a b = some r) :
    Observed step a b r := by
  unfold calls at ok
  cases ha : walk nodes step a with
  | none => rw [ha] at ok; cases ok
  | some u =>
    rw [ha] at ok
    cases u with
    | diverges => cases ok; exact .cycleFirst (diverges_sound ha)
    | done x =>
      cases hb : walk nodes step b with
      | none => simp [hb] at ok
      | some v =>
        cases v with
        | diverges =>
          simp [hb] at ok
          subst r
          exact .cycleSecond (done_sound ha) (diverges_sound hb)
        | done y =>
          simp [hb] at ok
          subst r
          exact .returned (done_sound ha) (done_sound hb)

theorem calls_iff [DecidableEq α] (ha : InScope nodes step a) (hb : InScope nodes step b) :
    calls nodes step a b = some r ↔ Observed step a b r := by
  refine ⟨calls_sound,fun obs => ?_⟩
  cases obs with
  | cycleFirst run => simp [calls,(diverges_iff ha).mpr run]
  | cycleSecond f run => simp [calls,(done_iff ha).mpr f,(diverges_iff hb).mpr run]
  | returned f g => simp [calls,(done_iff ha).mpr f,(done_iff hb).mpr g]

theorem Observed.unique (left : Observed step a b r) (right : Observed step a b s) : r = s := by
  cases left with
  | cycleFirst run =>
    cases right with
    | cycleFirst => rfl
    | cycleSecond f _ | returned f _ => exact False.elim (f.not_infinite run)
  | cycleSecond f run =>
    cases right with
    | cycleFirst other => exact False.elim (f.not_infinite other)
    | cycleSecond g _ => rw [f.unique g]
    | returned _ g => exact False.elim (g.not_infinite run)
  | returned f g =>
    cases right with
    | cycleFirst run => exact False.elim (f.not_infinite run)
    | cycleSecond _ run => exact False.elim (g.not_infinite run)
    | returned h i => rw [f.unique h,g.unique i]

/-- The old contract requires both returns in order. -/
def Keeps (step : α → Option (Edge α Nat)) (a b : α) (x y : Nat) : Prop :=
  Terminates step a x ∧ Terminates step b y

theorem keeps_iff (obs : Observed step a b r) : Keeps step a b x y ↔ r = .returned x y := by
  refine ⟨fun h => obs.unique (.returned h.1 h.2),?_⟩
  rintro rfl
  cases obs with
  | returned f g => exact ⟨f,g⟩

inductive Cause where
  | firstCycle | firstValue | secondCycle | secondValue
  deriving Repr, DecidableEq

def catalog : List Cause := [.firstCycle, .firstValue, .secondCycle, .secondValue]

def diagnose (x y : Nat) : Result → Option Cause
  | .cycleFirst => some .firstCycle
  | .cycleSecond u => if u ≠ x then some .firstValue else some .secondCycle
  | .returned u v =>
    if u ≠ x then some .firstValue else if v ≠ y then some .secondValue else none

/-- A local discrepancy at the second call needs an unchanged first return.
A differing first word already witnesses failure regardless of the suffix. -/
inductive Witness (step : α → Option (Edge α Nat)) (a b : α) (x y : Nat) : Cause → Prop where
  | firstCycle (first : Infinite step a) : Witness step a b x y .firstCycle
  | firstValue {u} (first : Terminates step a u) (diff : u ≠ x) :
      Witness step a b x y .firstValue
  | secondCycle (first : Terminates step a x) (second : Infinite step b) :
      Witness step a b x y .secondCycle
  | secondValue {v} (first : Terminates step a x) (second : Terminates step b v) (diff : v ≠ y) :
      Witness step a b x y .secondValue

theorem witness_iff {c : Cause} (obs : Observed step a b r) :
    Witness step a b x y c ↔ diagnose x y r = some c := by
  constructor
  · intro h
    cases h with
    | firstCycle run => rw [obs.unique (.cycleFirst run)]; rfl
    | firstValue f diff =>
      cases obs with
      | cycleFirst run => exact False.elim (f.not_infinite run)
      | cycleSecond g _ | returned g _ => simp [diagnose,g.unique f,diff]
    | secondCycle f run => rw [obs.unique (.cycleSecond f run)]; simp [diagnose]
    | secondValue f g diff => rw [obs.unique (.returned f g)]; simp [diagnose,diff]
  · intro h
    cases obs with
    | cycleFirst run =>
      cases h
      exact .firstCycle run
    | @cycleSecond u f run =>
      by_cases diff : u ≠ x
      · simp [diagnose,diff] at h
        exact h ▸ Witness.firstValue f diff
      · have eq := Decidable.not_not.mp diff
        subst u
        simp [diagnose] at h
        exact h ▸ Witness.secondCycle f run
    | @returned u v f g =>
      by_cases diff : u ≠ x
      · simp [diagnose,diff] at h
        exact h ▸ Witness.firstValue f diff
      · have eq := Decidable.not_not.mp diff
        subst u
        by_cases later : v ≠ y
        · simp [diagnose,later] at h
          exact h ▸ Witness.secondValue f g later
        · simp [diagnose,later] at h

theorem diagnose_none_iff : diagnose x y r = none ↔ r = .returned x y := by
  cases r with
  | cycleFirst => simp [diagnose]
  | cycleSecond u => by_cases eq : u = x <;> simp [diagnose,eq]
  | returned u v =>
    by_cases eq : u = x <;> by_cases same : v = y <;> simp [diagnose,eq,same]

theorem failure_iff (obs : Observed step a b r) :
    ¬ Keeps step a b x y ↔
      ∃ c ∈ catalog, Witness step a b x y c ∧ ∀ d, Witness step a b x y d → d = c := by
  rw [keeps_iff obs,← diagnose_none_iff]
  constructor
  · intro bad
    cases eq : diagnose x y r with
    | none => exact False.elim (bad eq)
    | some c =>
      refine ⟨c,by cases c <;> decide,(witness_iff obs).mpr eq,fun d hd => ?_⟩
      exact Option.some.inj (((witness_iff obs).mp hd).symm.trans eq)
  · rintro ⟨c,_,h,_⟩ eq
    cases eq.symm.trans ((witness_iff obs).mp h)

theorem replacement_complete {γ : Type} {old : γ → Option (Edge γ Nat)} {u v : γ}
    (prior : Observed old u v (.returned x y)) (obs : Observed step a b r) :
    Keeps old u v x y ∧ (¬ Keeps step a b x y ↔
      ∃ c ∈ catalog, Witness step a b x y c ∧ ∀ d, Witness step a b x y d → d = c) :=
  ⟨(keeps_iff prior).mpr rfl, failure_iff obs⟩

/-- The second site can be entirely unsupported when the first never returns. -/
theorem short_circuit [DecidableEq α] (loop : walk nodes step a = some .diverges) :
    calls nodes step a b = some .cycleFirst := by simp [calls,loop]

private def sample : Nat → Option (Edge Nat Nat)
  | 0 => some (.next 1)
  | 1 => some (.stop 11)
  | 2 => some (.next 3)
  | 3 => some (.next 2)
  | _ => none

example : calls [0,1,2,3] sample 2 8 = some .cycleFirst := by decide +kernel
example : calls [0,1,2,3] sample 0 2 = some (.cycleSecond 11) := by decide +kernel
example : (calls [0,1,2,3] sample 0 2).bind (diagnose 7 11) = some .firstValue := by decide +kernel
example : (calls [0,1,2,3] sample 0 2).bind (diagnose 11 7) = some .secondCycle := by decide +kernel
example : calls [0,1,2,3] sample 0 8 = none := by decide +kernel

end AbiLean.RelayCalls
