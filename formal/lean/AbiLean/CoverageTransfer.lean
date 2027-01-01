/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageFrontier

/-!
# From independent semantics to a partial artifact model

Scope is supplied on the real side. A policy selects channels and
directions per real input. The acquisition relation need not be
functional. Keeping a single convenient image or silently dropping
unparsed cases does not meet the translation obligations.
-/
namespace AbiLean.CoverageTransfer
open CoverageContract

inductive Side where
  | old | replacement
  deriving DecidableEq, Repr

abbrev Semantics (X E R F : Type) := X → Axis → Side → Behaviors E R F
abbrev Policy (X : Type) := X → Axis → Direction → Prop

variable {X Y Z E R F : Type}

def left : Direction → Side
  | .preserve => .old
  | .restrict => .replacement

def right : Direction → Side
  | .preserve => .replacement
  | .restrict => .old

def Compatible (s : Semantics X E R F) (p : Policy X) (x : X) :=
  ∀ a d, p x a d → Includes (s x a (left d)) (s x a (right d))

def Witness (m : Semantics Y E R F) (p : Policy X) (x : X) (y : Y)
    (a : Axis) (d : Direction) (t : Trace E R F) (k : Kind) :=
  p x a d ∧ m y a (left d) t ∧ Explains (m y a (right d)) t k

def LocalWitness (m : Semantics Y E R F) (p : Policy X) (x : X) (y : Y)
    (a : Axis) (d : Direction) (t : Trace E R F) (n : Nat) (k : Kind) :=
  p x a d ∧ m y a (left d) t ∧ Local (m y a (right d)) t n k

def Total (D : X → Prop) (f : X → Y → Prop) := ∀ x, D x → ∃ y, f x y

structure Translation (D : X → Prop) (s : Semantics X E R F) (f : X → Y → Prop)
    (m : Semantics Y E R F) : Prop where
  total : Total D f
  forward : ∀ x, D x → ∀ y, f x y → ∀ a b, Includes (s x a b) (m y a b)
  backward : ∀ x, D x → ∀ y, f x y → ∀ a b, Includes (m y a b) (s x a b)

variable {D : X → Prop} {s : Semantics X E R F} {f : X → Y → Prop}
  {m : Semantics Y E R F} {x : X} {y : Y}

def Reached (D : X → Prop) (f : X → Y → Prop) (y : Y) := ∃ x, D x ∧ f x y

theorem compose {g : Y → Z → Prop} {q : Semantics Z E R F}
    (first : Translation D s f m) (second : Translation (Reached D f) m g q) :
    Translation D s (fun x z => ∃ y, f x y ∧ g y z) q := by
  constructor
  · intro x hx
    obtain ⟨y,xy⟩ := first.total x hx
    obtain ⟨z,yz⟩ := second.total y ⟨x,hx,xy⟩
    exact ⟨z,y,xy,yz⟩
  · rintro x hx z ⟨y,xy,yz⟩ a b t h
    exact second.forward y ⟨x,hx,xy⟩ z yz a b t (first.forward x hx y xy a b t h)
  · rintro x hx z ⟨y,xy,yz⟩ a b t h
    exact first.backward x hx y xy a b t (second.backward y ⟨x,hx,xy⟩ z yz a b t h)

/-- A fixed observation scheme permits *some* faithful set semantics
exactly when it covers the domain and every ambiguous reading has
one and the same behavior set. No computability claim is used here. -/
def Stable (D : X → Prop) (s : Semantics X E R F) (f : X → Y → Prop) :=
  ∀ x, D x → ∀ z, D z → ∀ y, f x y → f z y → ∀ a b t, s x a b t ↔ s z a b t

def reconstruct (D : X → Prop) (s : Semantics X E R F) (f : X → Y → Prop) :
    Semantics Y E R F := fun y a b t => ∃ x, D x ∧ f x y ∧ s x a b t

theorem maximal : (∃ m, Translation D s f m) ↔ Total D f ∧ Stable D s f := by
  constructor
  · rintro ⟨_,h⟩
    refine ⟨h.total,?_⟩
    intro x hx z hz y xy zy a b t
    exact ⟨fun old => h.backward z hz y zy a b t (h.forward x hx y xy a b t old),
           fun new => h.backward x hx y xy a b t (h.forward z hz y zy a b t new)⟩
  · rintro ⟨cover,stable⟩
    refine ⟨reconstruct D s f,cover,fun x hx _ xy _ _ _ h => ⟨x,hx,xy,h⟩,?_⟩
    rintro x hx y xy a b t ⟨z,hz,zy,run⟩
    exact (stable x hx z hz y xy zy a b t).mpr run

/-- Maximal domain for a fixed candidate model. If an extractor
can return several artifacts, *each* must tell the truth. -/
def ExactAt (s : Semantics X E R F) (f : X → Y → Prop) (m : Semantics Y E R F)
    (x : X) :=
  (∃ y, f x y) ∧ ∀ y, f x y → ∀ a b t, s x a b t ↔ m y a b t

theorem domain_iff : Translation D s f m ↔ ∀ x, D x → ExactAt s f m x := by
  constructor
  · intro h x hx
    exact ⟨h.total _ hx,fun y xy a b t =>
      ⟨h.forward x hx y xy a b t,h.backward x hx y xy a b t⟩⟩
  · intro exactAt
    exact ⟨fun x hx => (exactAt x hx).1,
      fun x hx y xy a b t => ((exactAt x hx).2 y xy a b t).mp,
      fun x hx y xy a b t => ((exactAt x hx).2 y xy a b t).mpr⟩

theorem outside : ¬ ExactAt s f m x ↔
    (∀ y, ¬ f x y) ∨ ∃ y, f x y ∧ ∃ a b t,
      (s x a b t ∧ ¬ m y a b t) ∨ (m y a b t ∧ ¬ s x a b t) := by
  constructor
  · intro no
    by_cases has : ∃ y, f x y
    · right
      exact Classical.byContradiction fun absent => no ⟨has,by
        intro y xy a b t
        exact ⟨fun h => Classical.byContradiction fun miss =>
          absent ⟨y,xy,a,b,t,.inl ⟨h,miss⟩⟩,fun h => Classical.byContradiction fun miss =>
          absent ⟨y,xy,a,b,t,.inr ⟨h,miss⟩⟩⟩⟩
    · exact .inl fun y hit => has ⟨y,hit⟩
  · rintro (miss | ⟨y,hit,a,b,t,diff⟩) ⟨⟨z,ok⟩,same⟩
    · exact miss z ok
    · rcases diff with ⟨h,n⟩ | ⟨h,n⟩
      · exact n ((same y hit a b t).mp h)
      · exact n ((same y hit a b t).mpr h)

theorem transfer (h : Translation D s f m) (hx : D x) (xy : f x y) (p : Policy X) :
    ¬ Compatible s p x ↔ ∃ a d t, ∃ k ∈ catalog, Witness m p x y a d t k := by
  constructor
  · intro fail
    refine Classical.byContradiction fun missing => fail ?_
    intro a d enabled t old
    exact Classical.byContradiction fun lost => by
      have no : ¬ m y a (right d) t := fun new => lost (h.backward x hx y xy _ _ _ new)
      obtain ⟨k,mem,w⟩ := classify_iff.mp no
      exact missing ⟨a,d,t,k,mem,enabled,h.forward x hx y xy _ _ _ old,w⟩
  · rintro ⟨a,d,t,_,_,enabled,old,w⟩ compatible
    exact w.absent (h.forward x hx y xy _ _ _
      (compatible a d enabled t (h.backward x hx y xy _ _ _ old)))

/-- Exact condition for a finite-depth semantic witness for *each*
lost behavior of a requested orientation. -/
theorem local_transfer (h : Translation D s f m) (hx : D x) (xy : f x y)
    (p : Policy X) (a : Axis) (d : Direction) (on : p x a d) :
    ClosedAt (s x a (left d)) (s x a (right d)) ↔
    ∀ t, s x a (left d) t →
      (¬ s x a (right d) t ↔ ∃ n k, LocalWitness m p x y a d t n k) := by
  have eq : s x a (right d) = m y a (right d) :=
    funext fun t => propext ((domain_iff.mp h x hx).2 y xy _ _ t)
  rw [local_iff]
  constructor
  · intro tight t ok
    rw [tight t ok,eq]
    exact ⟨fun ⟨n,k,w⟩ => ⟨n,k,on,h.forward x hx y xy _ _ t ok,w⟩,
      fun ⟨n,k,_,_,w⟩ => ⟨n,k,w⟩⟩
  · intro available t ok
    rw [available t ok,eq]
    exact ⟨fun ⟨n,k,_,_,w⟩ => ⟨n,k,w⟩,
      fun ⟨n,k,w⟩ => ⟨n,k,on,h.forward x hx y xy _ _ t ok,w⟩⟩

end AbiLean.CoverageTransfer
