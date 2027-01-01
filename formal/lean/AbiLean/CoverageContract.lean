/- SPDX-License-Identifier: Apache-2.0 -/
import Init

/-!
# Independent contracts over sets of maximal observations

A finite sequence ends by returning, refusing or running silently
forever after the last visible event. A productive infinite sequence
has no final marker. Internal divergence is an observation of the
semantics, not an event a finite monitor can infer from a timeout.

The observation type is independent of the finite list of explanations.
A missing alternative must be absent from *all* matching target runs.
-/
namespace AbiLean.CoverageContract

inductive Axis where
  | source | binary | frozenBehavior | rebuiltBehavior
  deriving Repr, DecidableEq

inductive Direction where
  | preserve | restrict
  deriving Repr, DecidableEq

inductive End (R F : Type) where
  | returned (value : R)
  | refused (reason : F)
  | silent

inductive Trace (E R F : Type) where
  | finite (events : List E) (last : End R F)
  | infinite (events : Nat → E)

inductive Token (E R F : Type) where
  | event (e : E)
  | terminal (last : End R F)

variable {E R F : Type}
abbrev Behaviors (E R F : Type) := Trace E R F → Prop

def Trace.atIndex : Trace E R F → Nat → Token E R F
  | .finite xs last, n => match xs[n]? with
      | some e => .event e
      | none => .terminal last
  | .infinite f, n => .event (f n)

/-- Terminal tokens repeat only to allow uniform prefix comparison. -/
def Agree (x y : Trace E R F) (n : Nat) :=
  ∀ j, j < n → x.atIndex j = y.atIndex j

def Possible (ys : Behaviors E R F) (x : Trace E R F) (n : Nat) :=
  ∃ y, ys y ∧ Agree x y n

def Includes (xs ys : Behaviors E R F) := ∀ x, xs x → ys x

/-- Finite separators need only be complete at the requested traces. -/
def ClosedAt (xs ys : Behaviors E R F) :=
  ∀ x, xs x → (∀ n, Possible ys x n) → ys x

inductive Kind where
  | empty | event | returned | refused | silent | limit
  deriving DecidableEq, Repr

def catalog : List Kind := [.empty,.event,.returned,.refused,.silent,.limit]
theorem six : catalog.length = 6 ∧ catalog.Nodup := by decide
theorem mem (k : Kind) : k ∈ catalog := by cases k <;> decide

def classify : Token E R F → Kind
  | .event _ => .event
  | .terminal (.returned _) => .returned
  | .terminal (.refused _) => .refused
  | .terminal .silent => .silent

inductive Local (ys : Behaviors E R F) (x : Trace E R F) : Nat → Kind → Prop
  | empty (none : ∀ y, ¬ ys y) : Local ys x 0 .empty
  | next (n : Nat) (before : Possible ys x n) (now : ¬ Possible ys x (n+1)) :
      Local ys x (n+1) (classify (x.atIndex n))

/-- There is no point at which every target run has departed, even
though no one run follows this stream forever. -/
def Escapes (ys : Behaviors E R F) (f : Nat → E) :=
  (∀ n, Possible ys (.infinite f) n) ∧ ¬ ys (.infinite f)

inductive Explains (ys : Behaviors E R F) : Trace E R F → Kind → Prop
  | localAt {x n k} (w : Local ys x n k) : Explains ys x k
  | limit {f} (w : Escapes ys f) : Explains ys (.infinite f) .limit

variable {xs ys : Behaviors E R F} {x y : Trace E R F} {n m : Nat} {k j : Kind}

theorem Possible.shorten (p : Possible ys x n) (le : m ≤ n) : Possible ys x m := by
  obtain ⟨y,h,g⟩ := p
  exact ⟨y,h,fun i hi => g i (Nat.lt_of_lt_of_le hi le)⟩

theorem self (h : ys x) (n : Nat) : Possible ys x n := ⟨_,h,fun _ _ => rfl⟩

theorem Local.missing (w : Local ys x n k) : ¬ Possible ys x n := by
  cases w with
  | empty none => exact fun ⟨y,h,_⟩ => none y h
  | next _ _ now => exact now

theorem Local.earlier (w : Local ys x n k) (lt : m < n) : Possible ys x m := by
  cases w with
  | empty => contradiction
  | next _ before _ => exact before.shorten (by omega)

theorem Local.unique (w : Local ys x n k) (z : Local ys x m j) : n = m ∧ k = j := by
  have eq : n = m := by
    apply Nat.le_antisymm
    · exact Nat.le_of_not_gt fun h => z.missing (w.earlier h)
    · exact Nat.le_of_not_gt fun h => w.missing (z.earlier h)
  subst m
  cases w <;> cases z <;> exact ⟨rfl,rfl⟩

theorem finite_iff : (∃ n k, Local ys x n k) ↔ ∃ n, ¬ Possible ys x n := by
  constructor
  · rintro ⟨n,_,h⟩; exact ⟨n,h.missing⟩
  · rintro ⟨n,h⟩
    induction n with
    | zero => exact ⟨_,_,.empty fun y hy => h ⟨y,hy,fun j lt => by omega⟩⟩
    | succ n ih =>
      by_cases p : Possible ys x n
      · exact ⟨_,_,.next n p h⟩
      · exact ih p

private theorem suffix {as bs : List E} {a b : End R F}
    (ok : Agree (.finite as a) (.finite bs b) (as.length+1)) :
    as = bs ∧ a = b := by
  induction as generalizing bs with
  | nil =>
    have zero := ok 0 (by simp)
    cases bs <;> simp [Trace.atIndex] at zero
    exact ⟨rfl,zero⟩
  | cons head tail ih =>
    have zero := ok 0 (by simp)
    cases bs with
    | nil => simp [Trace.atIndex] at zero
    | cons first rest =>
      simp [Trace.atIndex] at zero
      have later : Agree (.finite tail a) (.finite rest b) (tail.length+1) := by
        intro i hi
        simpa [Trace.atIndex] using ok (i+1) (by simpa using hi)
      obtain ⟨rfl,rfl⟩ := ih later
      exact ⟨by rw [zero],rfl⟩

theorem terminal {as : List E} {a : End R F}
    (h : Possible ys (.finite as a) (as.length+1)) : ys (.finite as a) := by
  obtain ⟨y,hy,g⟩ := h
  cases y with
  | finite bs b =>
    obtain ⟨rfl,rfl⟩ := suffix g
    exact hy
  | infinite f =>
    have contra := g as.length (by omega)
    simp [Trace.atIndex,List.getElem?_eq_none (Nat.le_refl as.length)] at contra

theorem Explains.absent (h : Explains ys x k) : ¬ ys x := by
  cases h with
  | localAt w => exact fun hx => w.missing (self hx _)
  | limit w => exact w.2

theorem Explains.unique (h : Explains ys x k) (g : Explains ys x j) : k = j := by
  cases h with
  | localAt w =>
    cases g with
    | localAt z => exact (w.unique z).2
    | limit z => exact (w.missing (z.1 _)).elim
  | limit w =>
    cases g with
    | localAt z => exact (z.missing (w.1 _)).elim
    | limit => rfl

theorem classify_iff : ¬ ys x ↔ ∃ k ∈ catalog, Explains ys x k := by
  constructor
  · intro missing
    by_cases all : ∀ n, Possible ys x n
    · cases x with
      | finite as a => exact (missing (terminal (all _))).elim
      | infinite f => exact ⟨_,mem _,.limit ⟨all,missing⟩⟩
    · have some : ∃ n, ¬ Possible ys x n := by
        exact Classical.byContradiction fun no => all fun n =>
          Classical.byContradiction fun fail => no ⟨n,fail⟩
      obtain ⟨_,k,w⟩ := finite_iff.mpr some
      exact ⟨k,mem _,.localAt w⟩
  · rintro ⟨_,_,h⟩; exact h.absent

theorem loss_iff : ¬ Includes xs ys ↔ ∃ x, xs x ∧ ∃ k ∈ catalog, Explains ys x k := by
  constructor
  · intro h
    exact Classical.byContradiction fun no => h fun x hx =>
      Classical.byContradiction fun fail => no ⟨x,hx,classify_iff.mp fail⟩
  · rintro ⟨x,hx,_,_,w⟩ incl
    exact w.absent (incl x hx)

theorem local_iff : ClosedAt xs ys ↔
    ∀ x, xs x → (¬ ys x ↔ ∃ n k, Local ys x n k) := by
  constructor
  · intro closed x old
    constructor
    · intro miss
      obtain ⟨_,_,why⟩ := classify_iff.mp miss
      cases why with
      | localAt w => exact ⟨_,_,w⟩
      | limit w => exact (miss (closed _ old w.1)).elim
    · rintro ⟨_,_,w⟩ hit
      exact w.missing (self hit _)
  · intro localTest x old all
    exact Classical.byContradiction fun miss => by
      obtain ⟨_,_,w⟩ := (localTest _ old).mp miss
      exact w.missing (all _)

end AbiLean.CoverageContract
