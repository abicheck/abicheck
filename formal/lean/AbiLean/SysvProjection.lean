/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvBoundary

/-!
# When does a SysV projection lose no finite client failure?

Start with steps and final results defined without ABI slots. A simulation
justifies each hidden step and links each visible one to a request and its
reply. The same observation map and frozen consumer are used on both sides.
The conclusion identifies two actual transitions, even when the number of
internal steps differs. It does not assert that a first difference is itself
a violation, that every machine has such a simulation, or that a run ends.
-/
namespace AbiLean.SysvProjection
open SysvBoundary

variable {S I O R : Type}

structure Machine (S R : Type) where
  step : S → S → Prop
  stop : S → R → Prop

abbrev Path (S : Type) := List (S × S)
abbrev Contact (I O : Type) := Request I × O
abbrev View (S I O : Type) := S × S → Option (Contact I O)

/-- All finite executions reaching a specified observation, including
explicit refusals if these are part of the independent result type. -/
inductive Ends (m : Machine S R) : S → Path S → R → Prop
  | stop : m.stop s r → Ends m s [] r
  | step : m.step s t → Ends m t rest r → Ends m s ((s, t) :: rest) r

/-- Obligations of one implementation, with no reference to a second
release, a global verdict, or the positions of any divergent transitions.
Histories in SysvBoundary are newest first. Paths here run forwards. -/
structure Simulation (m : Machine S R) (view : View S I O)
    (b : Boundary I O) where
  rel : S → List (Contact I O) → Consumer I O R → Prop
  finish : ∀ {s h c r}, rel s h c → m.stop s r → c = .done r
  silent : ∀ {s h c t}, rel s h c → m.step s t → view (s,t) = none → rel t h c
  visible : ∀ {s h c t q a}, rel s h c → m.step s t → view (s,t) = some (q,a) →
    ∃ k, c = .next q k ∧ b h q = a ∧ rel t ((q,a) :: h) (k a)

inductive Matches (b : Boundary I O) :
    List (Contact I O) → Consumer I O R → List (Contact I O) → R → Prop
  | done : Matches b h (.done r) [] r
  | next : b h q = a → Matches b ((q,a) :: h) (k a) rest r →
      Matches b h (.next q k) ((q,a) :: rest) r

variable {m : Machine S R} {view : View S I O} {b : Boundary I O}
  {s : S} {path : Path S} {r : R} {h : List (Contact I O)} {c : Consumer I O R}

theorem project (sim : Simulation m view b) (start : sim.rel s h c)
    (exec : Ends m s path r) : Matches b h c (path.filterMap view) r := by
  induction exec generalizing h c with
  | stop halt =>
    rw [sim.finish start halt]
    exact .done
  | @step s t rest r step _ ih =>
    rw [List.filterMap_cons]
    cases e : view (s,t) with
    | none => exact ih (sim.silent start step e)
    | some contact =>
      obtain ⟨q,a⟩ := contact
      obtain ⟨k, rfl, ans, rel⟩ := sim.visible start step e
      exact .next ans (ih rel)

/-- Any larger common budget works, regardless of silent steps. -/
theorem reproduced {events : List (Contact I O)} (ok : Matches b h c events r)
    {fuel : Nat} (enough : events.length ≤ fuel) : run b h fuel c = some r := by
  induction ok generalizing fuel with
  | done => cases fuel <;> rfl
  | next ans _ ih =>
    cases fuel with
    | zero => simp at enough
    | succ fuel =>
      simp only [run, ans]
      exact ih (Nat.le_of_succ_le_succ enough)

theorem same_result_of_representatives {K : Type}
    (part : ContactPartition (Output := O) I K)
    {old new : Boundary I O} {s₁ s₂ : S} {p₁ p₂ : Path S} {u v : R}
    (a : Simulation m view old) (d : Simulation m view new)
    (init₁ : a.rel s₁ [] c) (init₂ : d.rel s₂ [] c)
    (left : Ends m s₁ p₁ u) (right : Ends m s₂ p₂ v)
    (preserves : ∀ (provider : Boundary I O), provider = old ∨ provider = new →
      ∀ history request,
        let rep := part.representative (part.classify history request)
        provider history request = provider rep.1 rep.2)
    (agree : ∀ key ∈ part.keys,
      let rep := part.representative key
      old rep.1 rep.2 = new rep.1 rep.2) : u = v := by
  let fuel := max (p₁.filterMap view).length (p₂.filterMap view).length
  have eq := compare_by_representative part old new preserves agree [] fuel c
  rw [reproduced (project a init₁ left) (Nat.le_max_left _ _),
    reproduced (project d init₂ right) (Nat.le_max_right _ _)] at eq
  exact Option.some.inj eq

/-- In particular, distinct terminating outcomes from the same initial
state preclude such a deterministic simulation. -/
theorem unique_result (sim : Simulation m view b) (start : sim.rel s h c)
    {p₁ p₂ : Path S} {u v : R} (left : Ends m s p₁ u) (right : Ends m s p₂ v) : u = v := by
  let fuel := max (p₁.filterMap view).length (p₂.filterMap view).length
  have l := reproduced (project sim start left) (fuel := fuel) (Nat.le_max_left _ _)
  have r := reproduced (project sim start right) (fuel := fuel) (Nat.le_max_right _ _)
  exact Option.some.inj (l.symm.trans r)

/-- A concrete transition at the first divergent position, after erasing
only internal steps. The prefix retains both requests and answers. -/
def Occurs (v : View S I O) (p : Path S) (prior : List (Contact I O))
    (q : Request I) (a : O) : Prop :=
  ∃ before edge after, p = before ++ edge :: after ∧
    before.filterMap v = prior ∧ v edge = some (q,a)

private theorem lift_event {prior tail : List (Contact I O)} {q : Request I} {a : O}
    (proj : path.filterMap view = prior ++ (q,a) :: tail) : Occurs view path prior q a := by
  induction path generalizing prior with
  | nil => simp at proj
  | cons edge rest ih =>
    rw [List.filterMap_cons] at proj
    cases eq : view edge with
    | none =>
      rw [eq] at proj
      obtain ⟨l,x,r,rfl,same,seen⟩ := ih proj
      exact ⟨edge :: l,x,r,rfl,by simp [eq,same],seen⟩
    | some event =>
      rw [eq] at proj
      cases prior with
      | nil =>
        have matchHead : event = (q,a) := (List.cons.inj proj).1
        exact ⟨[],edge,rest,rfl,rfl,eq.trans (congrArg some matchHead)⟩
      | cons e es =>
        obtain ⟨rfl, tailEq⟩ := List.cons.inj proj
        obtain ⟨l,x,r,rfl,same,seen⟩ := ih tailEq
        exact ⟨edge :: l,x,r,rfl,by simp [eq,same],seen⟩

private theorem first_contact {old new : Boundary I O}
    {xs ys : List (Contact I O)} {u v : R}
    (left : Matches old h c xs u) (right : Matches new h c ys v) (ne : u ≠ v) :
    ∃ pre q a d l r, xs = pre ++ (q,a) :: l ∧ ys = pre ++ (q,d) :: r ∧
      a ≠ d ∧ FirstMismatch old new h xs.length c q.slot := by
  induction left generalizing ys with
  | done => cases right; exact (ne rfl).elim
  | @next h q a k rest u answer _ ih =>
    cases right with
    | @next _ _ d _ suffix _ reply later =>
      by_cases same : a = d
      · cases same
        obtain ⟨pre,req,x,y,l,r,eq₁,eq₂,diff,f⟩ := ih later ne
        refine ⟨(q,a) :: pre,req,x,y,l,r,?_,?_,diff,?_⟩
        · rw [eq₁]; rfl
        · rw [eq₂]; rfl
        · apply FirstMismatch.later (answer.trans reply.symm)
          rw [answer]
          exact f
      · exact ⟨[],q,a,d,rest,suffix,rfl,rfl,same,
          .here (by rw [answer,reply]; exact same)⟩

/-- A directed regression of a fixed client contract has a concrete pair
of differing contacts. Neither path length nor the input type is bounded. -/
theorem no_omission {old new : Boundary I O} {s₁ s₂ : S} {p₁ p₂ : Path S} {u v : R}
    (a : Simulation m view old) (d : Simulation m view new)
    (init₁ : a.rel s₁ [] c) (init₂ : d.rel s₂ [] c)
    (left : Ends m s₁ p₁ u) (right : Ends m s₂ p₂ v)
    (accepts : R → Prop) (good : accepts u) (bad : ¬ accepts v) :
    ∃ pre q x y, Occurs view p₁ pre q x ∧ Occurs view p₂ pre q y ∧ x ≠ y ∧
      q.slot ∈ slots ∧ q.slot.operation ∈ operations ∧
      FirstMismatch old new [] (p₁.filterMap view).length c q.slot := by
  have ne : u ≠ v := fun e => bad (e ▸ good)
  obtain ⟨pre,q,x,y,_,_,eq₁,eq₂,diff,first⟩ :=
    first_contact (project a init₁ left) (project d init₂ right) ne
  exact ⟨pre,q,x,y,lift_event eq₁,lift_event eq₂,diff,slot_complete _,
    operation_complete _,first⟩

/-- A collision on the whole projected path rules out *any* pair of
simulations for that view, however the providers are implemented. -/
theorem collision {old new : Boundary I O} {s₁ s₂ : S} {p₁ p₂ : Path S} {u v : R}
    (left : Ends m s₁ p₁ u) (right : Ends m s₂ p₂ v)
    (same : p₁.filterMap view = p₂.filterMap view) (diff : u ≠ v)
    (a : Simulation m view old) (d : Simulation m view new)
    (init₁ : a.rel s₁ [] c) (init₂ : d.rel s₂ [] c) : False := by
  obtain ⟨pre,q,x,y,l,r,eq₁,eq₂,ne,_⟩ :=
    first_contact (project a init₁ left) (project d init₂ right) diff
  rw [eq₁,eq₂,List.append_cancel_left_eq] at same
  exact ne (congrArg Prod.snd (List.cons.inj same).1)

/-- Every branch is finite and every leaf returns an explicit result.
An infinite silent tail and a stuck state are both excluded. -/
inductive Settles (m : Machine S R) : S → Prop where
  | node {s : S} : ((∃ r, m.stop s r) ∨ ∃ t, m.step s t) →
      (∀ t, m.step s t → Settles m t) → Settles m s

/-- Additional proof obligations to cover all maximal paths in this
terminating fragment. Only silent steps need a numerical rank. -/
structure Progress (sim : Simulation m view b) where
  rank : S → Nat
  live : ∀ {s h c}, sim.rel s h c → (∃ r, m.stop s r) ∨ ∃ t, m.step s t
  decreases : ∀ {s h c t}, sim.rel s h c → m.step s t → view (s,t) = none →
    rank t < rank s

private theorem settle_at (sim : Simulation m view b) (p : Progress sim)
    (start : sim.rel s h c)
    (advance : ∀ q k, c = .next q k → ∀ a t, sim.rel t ((q,a) :: h) (k a) → Settles m t) :
    Settles m s := by
  generalize ht : p.rank s = n
  induction n using Nat.strongRecOn generalizing s with
  | ind n ih =>
    refine .node (p.live start) ?_
    intro t step
    cases e : view (s,t) with
    | none =>
      exact ih (p.rank t) (by rw [← ht]; exact p.decreases start step e)
        (sim.silent start step e) rfl
    | some pair =>
      obtain ⟨q,a⟩ := pair
      obtain ⟨k,eq,_,rel⟩ := sim.visible start step e
      exact advance q k eq a t rel

theorem settles (sim : Simulation m view b) (p : Progress sim)
    (start : sim.rel s h c) : Settles m s := by
  induction c generalizing s h with
  | done r =>
    apply settle_at sim p start
    intro _ _ eq
    cases eq
  | next q k after =>
    apply settle_at sim p start
    intro req resume eq a t rel
    cases eq
    exact after a rel

theorem Settles.exists_run (ok : Settles m s) : ∃ path r, Ends m s path r := by
  induction ok with
  | node live _ ih =>
    rcases live with ⟨r, stop⟩ | ⟨t, step⟩
    · exact ⟨[], r, .stop stop⟩
    · obtain ⟨rest, r, tail⟩ := ih t step
      exact ⟨_, r, .step step tail⟩

theorem total_result (sim : Simulation m view b) (p : Progress sim)
    (start : sim.rel s h c) :
    Settles m s ∧ ∃ r, (∃ path, Ends m s path r) ∧ ∀ path v, Ends m s path v → v = r := by
  have all := settles sim p start
  obtain ⟨path,r,run⟩ := all.exists_run
  exact ⟨all,r,⟨path,run⟩,fun _ _ other => unique_result sim start other run⟩

/-- Exactness criterion for *any* proposed observation map, including a
pair of program snapshots. A single collision with different contract
verdicts excludes every classifier that only sees the projection. -/
theorem factors_iff {Raw Model : Type} (observe : Raw → Model) (ok : Raw → Prop) :
    (∃ judge : Model → Prop, ∀ r, ok r ↔ judge (observe r)) ↔
      (∀ r s, observe r = observe s → (ok r ↔ ok s)) := by
  constructor
  · rintro ⟨judge,exactly⟩ r s same
    rw [exactly r, exactly s, same]
  · intro invariant
    refine ⟨fun v => ∃ r, observe r = v ∧ ok r, ?_⟩
    intro r
    exact ⟨fun good => ⟨r,rfl,good⟩, fun ⟨s,same,good⟩ => (invariant s r same).mp good⟩

namespace Limits

/-- One label suffices for any total semantics if the reply may already
contain the entire answer. Counting labels alone cannot justify a view. -/
theorem one_label (slot : Slot) (semantics : I → R) :
    ∃ b : Boundary I R, ∀ i, run b [] 1 (.next ⟨slot,i⟩ .done) = some (semantics i) :=
  ⟨fun _ q => semantics q.input, fun _ => rfl⟩

def spin : Machine Unit Unit := ⟨fun _ _ => True, fun _ _ => False⟩
def hidden : View Unit Unit Unit := fun _ => none
def idle : Boundary Unit Unit := fun _ _ => ()

def silentSimulation : Simulation spin hidden idle where
  rel := fun _ _ c => c = .done ()
  finish := by intro _ _ _ _ _ impossible; cases impossible
  silent := by intro _ _ _ _ rel _ _; exact rel
  visible := by intro _ _ _ _ _ _ _ _ impossible; cases impossible

/-- The initial state satisfies the simulation, and the abstract client
returns. The concrete loop has no terminating execution or progress proof. -/
theorem silent_loop :
    silentSimulation.rel () [] (.done ()) ∧ run idle [] 0 (.done ()) = some () ∧
    (¬ ∃ path r, Ends spin () path r) ∧ ¬ Nonempty (Progress silentSimulation) := by
  refine ⟨rfl,rfl,?_,?_⟩
  · rintro ⟨path,r,exec⟩
    have never : ∀ s p v, Ends spin s p v → False := by
      intro s p v e
      induction e with
      | stop impossible => exact impossible
      | step _ _ ih => exact ih
    exact never _ _ _ exec
  · rintro ⟨p⟩
    have initial : silentSimulation.rel () [] (.done ()) := rfl
    exact Nat.lt_irrefl _ (p.decreases (t := ()) initial trivial rfl)

end Limits

end AbiLean.SysvProjection
