/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.CoverageFrontier

/-!
# Finite branching at the observation boundary is sufficient

For a fixed visible event there are finitely many possible successor
states. The state space and event alphabet need not be finite. The
semantics includes every infinite path, without a hidden fairness filter.
Terminal outcomes at a state include refusals and silent divergence.
-/
namespace AbiLean.CoverageBranching
open CoverageContract

structure Graph (S E R F : Type) where
  next : S → E → List S
  ends : S → End R F → Prop

variable {S E R F : Type} (g : Graph S E R F)

inductive Finite : S → List E → End R F → Prop
  | done {s z} (ok : g.ends s z) : Finite s [] z
  | step {s t e rest z} (edge : t ∈ g.next s e) (more : Finite t rest z) :
      Finite s (e :: rest) z

def runs (s : S) : Behaviors E R F
  | .finite es z => Finite g s es z
  | .infinite f => ∃ route : Nat → S, route 0 = s ∧
      ∀ n, route (n+1) ∈ g.next (route n) (f n)

def tail (f : Nat → E) := fun i => f (i+1)
def matchesTo (s : S) (f : Nat → E) (n : Nat) :=
  Possible (runs g s) (.infinite f) n

variable {s : S} {f : Nat → E} {n : Nat}

theorem one (possible : matchesTo g s f (n+1)) :
    ∃ t ∈ g.next s (f 0), matchesTo g t (tail f) n := by
  obtain ⟨y,run,eq⟩ := possible
  have first := eq 0 (by omega)
  cases y with
  | finite es z =>
    change Finite g s es z at run
    cases run with
    | done => simp [Trace.atIndex] at first
    | @step _ t e rest _ edge more =>
      simp [Trace.atIndex] at first
      subst e
      refine ⟨t,edge,.finite rest z,more,?_⟩
      intro j lt
      simpa [Trace.atIndex,tail] using eq (j+1) (by omega)
  | infinite h =>
    obtain ⟨path,rfl,edges⟩ := run
    have same : f 0 = h 0 := Token.event.inj first
    refine ⟨path 1,same.symm ▸ edges 0,.infinite (tail h),?_,?_⟩
    · exact ⟨fun i => path (i+1),rfl,fun i => edges (i+1)⟩
    · exact fun j lt => eq (j+1) (by omega)

private theorem uniform (ss : List S)
    (fails : ∀ t ∈ ss, ¬ ∀ n, matchesTo g t f n) :
    ∃ n, ∀ t ∈ ss, ¬ matchesTo g t f n := by
  induction ss with
  | nil => exact ⟨0,by simp⟩
  | cons t ss ih =>
    obtain ⟨m,fail⟩ := Classical.not_forall.mp (fails t (by simp))
    obtain ⟨n,rest⟩ := ih fun s h => fails s (by simp [h])
    refine ⟨m+n,?_⟩
    intro u mem ok
    rcases List.mem_cons.mp mem with rfl | inside
    · exact fail (Possible.shorten ok (by omega))
    · exact rest _ inside (Possible.shorten ok (by omega))

theorem successor (all : ∀ n, matchesTo g s f n) :
    ∃ t ∈ g.next s (f 0), ∀ n, matchesTo g t (tail f) n := by
  exact Classical.byContradiction fun no => by
    obtain ⟨n,stop⟩ := uniform g (f := tail f) (g.next s (f 0))
      (fun t edge ok => no ⟨t,edge,ok⟩)
    obtain ⟨t,edge,more⟩ := one g (all (n+1))
    exact stop t edge more

abbrev viable (f : Nat → E) (n : Nat) :=
  { t : S // ∀ k, matchesTo g t (fun j => f (n+j)) k }

theorem path (all : ∀ n, matchesTo g s f n) : runs g s (.infinite f) := by
  let seed : viable g f 0 := ⟨s,by simpa using all⟩
  have step (n : Nat) (q : viable g f n) :
      ∃ t : viable g f (n+1), t.val ∈ g.next q.val (f n) := by
    obtain ⟨t,edge,more⟩ := successor g q.property
    refine ⟨⟨t,?_⟩,edge⟩
    simpa [tail,Nat.add_assoc,Nat.add_comm 1] using more
  let walk : ∀ n, viable g f n := Nat.rec (motive := viable g f)
    seed (fun n q => Classical.choose (step n q))
  unfold runs
  refine ⟨fun n => (walk n).val,?_,?_⟩
  · have init : walk Nat.zero = seed := by rfl
    exact congrArg Subtype.val init
  · intro n
    exact Classical.choose_spec (step n (walk n))

theorem closed (s : S) (xs : Behaviors E R F) : ClosedAt xs (runs g s) := by
  intro x _ all
  cases x with
  | finite es z => exact terminal (all _)
  | infinite f => exact path g all

theorem complete (s : S) (x : Trace E R F) :
    ¬ runs g s x ↔ ∃ n k, Local (runs g s) x n k :=
  (local_iff.mp (closed g s (fun _ => True))) x trivial

end AbiLean.CoverageBranching
