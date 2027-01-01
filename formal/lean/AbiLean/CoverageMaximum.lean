/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageBinary
import AbiLean.CoverageSource
import AbiLean.CoverageBranching

/-!
# Greatest admissible domain for faithful translation and local explanations

Fix the external semantics, policy, observation channels, extractor,
and proposed model. The largest domain below is a mathematical boundary.
A claim for a named real platform still requires an independently given
scope and a proof that each point lies inside the boundary.
-/
namespace AbiLean.CoverageMaximum
open CoverageContract CoverageTransfer
variable {X Y E R F : Type} {D : X → Prop} {s : Semantics X E R F}
  {f : X → Y → Prop} {m : Semantics Y E R F} {p : Policy X} {x : X}

def Within (s : Semantics X E R F) (f : X → Y → Prop) (m : Semantics Y E R F)
    (p : Policy X) (x : X) :=
  ExactAt s f m x ∧ ∀ a d, p x a d → ClosedAt (s x a (left d)) (s x a (right d))

def Certified (D : X → Prop) (s : Semantics X E R F) (f : X → Y → Prop)
    (m : Semantics Y E R F) (p : Policy X) :=
  Translation D s f m ∧ ∀ x, D x → ∀ y, f x y → ∀ a d, p x a d →
    ∀ t, s x a (left d) t →
      (¬ s x a (right d) t ↔ ∃ n k, LocalWitness m p x y a d t n k)

theorem maximal_iff :
    Certified D s f m p ↔ ∀ x, D x → Within s f m p x := by
  constructor
  · rintro ⟨h,localAt⟩ x hx
    obtain ⟨y,hit⟩ := h.total _ hx
    exact ⟨domain_iff.mp h x hx,fun a d on =>
      (local_transfer h hx hit p a d on).mpr (localAt x hx y hit a d on)⟩
  · intro within
    have h := domain_iff.mpr fun x hx => (within x hx).1
    exact ⟨h,fun x hx y hit a d on =>
      (local_transfer h hx hit p a d on).mp ((within x hx).2 a d on)⟩

theorem greatest (s : Semantics X E R F) (f : X → Y → Prop) (m : Semantics Y E R F)
    (p : Policy X) : Certified (Within s f m p) s f m p :=
  maximal_iff.mpr fun _ h => h

/-- A failure at the frontier is either an extraction gap, an observation
invented or omitted, or a required infinite trace approximated by every
finite prefix and absent from the target. -/
theorem outside_iff : ¬ Within s f m p x ↔
    (∀ y, ¬ f x y) ∨
    (∃ y, f x y ∧ ∃ a b t, (s x a b t ∧ ¬ m y a b t) ∨ (m y a b t ∧ ¬ s x a b t)) ∨
    (∃ a d stream, p x a d ∧ s x a (left d) (.infinite stream) ∧
      Escapes (s x a (right d)) stream) := by
  constructor
  · intro miss
    by_cases e : ExactAt s f m x
    · right; right
      refine Classical.byContradiction fun no => miss ⟨e,?_⟩
      rintro a d on t ok all
      cases t with
      | finite es z => exact terminal (all _)
      | infinite stream =>
        exact Classical.byContradiction fun fail => no ⟨a,d,stream,on,ok,all,fail⟩
    · exact (outside.mp e).elim Or.inl (fun h => .inr (.inl h))
  · rintro (none | wrong | ⟨a,d,stream,on,ok,limit⟩) ⟨e,closed⟩
    · exact outside.mpr (.inl none) e
    · exact outside.mpr (.inr wrong) e
    · exact limit.2 (closed a d on _ ok limit.1)

/-- In a certified profile the detector needs no limit label. The
semantic prefix proof may require reasoning about all target paths. -/
theorem local_complete (cert : Certified D s f m p) (hx : D x) {y : Y} (hit : f x y) :
    ¬ Compatible s p x ↔ ∃ a d t n k, k ∈ catalog ∧ k ≠ .limit ∧
       LocalWitness m p x y a d t n k := by
  constructor
  · intro fail
    obtain ⟨a,d,t,_,_,on,seen,w⟩ := (transfer cert.1 hx hit p).mp fail
    have leftSeen := cert.1.backward _ hx _ hit _ _ _ seen
    have gone : ¬ s x a (right d) t :=
      fun h => w.absent (cert.1.forward _ hx _ hit _ _ _ h)
    obtain ⟨n,k,localAt⟩ := (cert.2 x hx y hit a d on t leftSeen).mp gone
    refine ⟨a,d,t,n,k,mem _,?_,localAt⟩
    cases localAt.2.2 with
    | empty => decide
    | next n _ _ =>
      cases t.atIndex n with
      | event => simp [classify]
      | terminal e => cases e <;> simp [classify]
  · rintro ⟨a,d,t,n,k,inside,_,on,seen,w⟩
    exact (transfer cert.1 hx hit p).mpr ⟨a,d,t,k,inside,on,seen,.localAt w⟩

theorem finite (h : Translation D s f m)
    (stop : ∀ x, D x → ∀ a b t, s x a b t → ∃ events last, t = .finite events last) :
    Certified D s f m p :=
  maximal_iff.mpr fun x hx => ⟨domain_iff.mp h x hx,fun a d _ =>
    terminating_closed (stop x hx a (left d))⟩

theorem timed (l r : GnuImage.Raw) (policy : Policy CoverageTimed.Families) :
    Certified (CoverageTimed.domain l r) (CoverageTimed.raw l r) (CoverageTimed.extract l r)
      CoverageTimed.model policy := by
  apply finite (CoverageTimed.translated l r)
  rintro _ _ _ _ _ ⟨_,_,_,_,result⟩
  exact ⟨_,_,result⟩

theorem source (policy : Policy CoverageSource.Input) :
    Certified CoverageSource.Domain CoverageSource.semantics CoverageSource.extract
      CoverageSource.model policy := by
  apply finite CoverageSource.translation
  rintro _ _ _ _ _ ⟨_,⟨_,rfl⟩ | ⟨_,rfl⟩⟩ <;> exact ⟨_,_,rfl⟩

end AbiLean.CoverageMaximum
