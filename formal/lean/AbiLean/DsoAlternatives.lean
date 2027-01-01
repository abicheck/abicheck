/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeDomain

/-!
# Nondeterministic deployment choices

A deployment permits a set of ordered scopes. For each possible new
scope the client must return a value possible under some old scope.
The old set is a positive specification: old loader failures do not
authorize new failures. This is directional refinement, not pairwise
equality across independent choices. No fairness rule is needed here.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoCall
open SysvBoundary (Slot)

abbrev Choices := Scope → Prop

def Allows (app : Bytes) (prior : Choices) (v : Nat) : Prop :=
  ∃ s, prior s ∧ ∃ provider, Possible app s (.returned provider v)

def Preserves (app : Bytes) (prior next : Choices) : Prop :=
  ∀ s, next s → ∀ b, Bias b → ∀ di ax,
    ∃ p v, Observes app s b di ax (.returned p v) ∧ Allows app prior v

/-- A novel value is evidenced by a single new run and exclusion from
the old set. The exclusion can be a universal obligation on an infinite
set. A finite check for finite lists is proved below. -/
inductive Counterexample (app : Bytes) (prior : Choices) (s : Scope) : Slot → Prop
  | rejected {k} (h : Rejection app s k) : Counterexample app prior s k
  | extra {p v} (run : Possible app s (.returned p v)) (outside : ¬ Allows app prior v) :
      Counterexample app prior s .result

variable {app : Bytes} {prior next : Choices} {s : Scope} {q : Reply}

/-- Refinement composes even if the intermediate deployment permits
several scope orders and different orders realize the same value. -/
theorem Preserves.allows {v : Nat} (h : Preserves app prior next)
    (occurs : Allows app next v) : Allows app prior v := by
  obtain ⟨s,mem,_,b,di,ax,hb,run⟩ := occurs
  obtain ⟨_,_,other,allowed⟩ := h s mem b hb di ax
  cases run.unique other
  exact allowed

theorem Preserves.trans {later : Choices}
    (a : Preserves app prior next) (b : Preserves app next later) :
    Preserves app prior later := by
  intro s mem bias hb di ax
  obtain ⟨p,v,run,allowed⟩ := b s mem bias hb di ax
  exact ⟨p,v,run,a.allows allowed⟩

theorem preserves_iff (domain : ∀ s, next s → Supported app s) :
    Preserves app prior next ↔
      ∀ s, next s → ∃ p v, Possible app s (.returned p v) ∧ Allows app prior v := by
  constructor
  · intro all s mem
    have hb : Bias 0x500000 := by unfold Bias; decide
    obtain ⟨p,v,run,allowed⟩ := all s mem _ hb 0 0
    exact ⟨p,v,⟨_,_,_,hb,run⟩,allowed⟩
  · intro ok s mem b hb di ax
    obtain ⟨q,h⟩ := all_inputs.2.mp (domain s mem)
    obtain ⟨p,v,run,allowed⟩ := ok s mem
    have eq := (possible_iff h).mp run
    exact ⟨p,v,eq ▸ realizes h hb,allowed⟩

theorem alternatives_complete (domain : ∀ s, next s → Supported app s) :
    ¬ Preserves app prior next ↔
      ∃ s, next s ∧ ∃ k ∈ slots, Counterexample app prior s k := by
  rw [preserves_iff domain]
  constructor
  · intro h
    obtain ⟨s,miss⟩ := Classical.not_forall.mp h
    have mem := Classical.byContradiction (fun hn => miss (fun hs => (hn hs).elim))
    refine ⟨s,mem,?_⟩
    obtain ⟨q,ok⟩ := all_inputs.2.mp (domain s mem)
    have hb : Bias 0x500000 := by unfold Bias; decide
    have run : Observes app s 0x500000 0 0 (event q) := realizes ok hb
    generalize event q = e at run
    cases run with
    | absent res => exact ⟨.dependency,by decide,.rejected (.dependency res)⟩
    | version res => exact ⟨.versionAdmission,by decide,.rejected (.version res)⟩
    | symbol res => exact ⟨.name,by decide,.rejected (.symbol res)⟩
    | @returned c n w arg v res steps =>
      have actual : Possible app s (.returned w.raw v) :=
        ⟨_,_,_,hb,.returned res steps⟩
      exact ⟨.result,by decide,.extra actual (fun h => miss (fun _ => ⟨_,_,actual,h⟩))⟩
  · rintro ⟨s,mem,k,_,bad⟩ all
    obtain ⟨q,ok⟩ := all_inputs.2.mp (domain s mem)
    obtain ⟨p,v,run,allowed⟩ := all s mem
    cases bad with
    | rejected h =>
      obtain ⟨_,_,_,_,obs⟩ := run
      cases obs with
      | returned res _ => exact h.excludes ⟨_,_,_,res⟩
    | extra actual outside =>
      have e := ((possible_iff ok).mp actual).symm.trans ((possible_iff ok).mp run)
      cases e
      exact outside allowed

/-- Abort the batch on an unsupported input. Dropping just that choice
could turn an unverified deployment into an apparent success. -/
def evaluate (app : Bytes) : List Scope → Option (List Event)
  | [] => some []
  | s::ss => do
    let q ← inspect app s
    let rest ← evaluate app ss
    return event q :: rest

def covers (app : Bytes) (ss : List Scope) := ∀ s ∈ ss, Supported app s

theorem evaluate_iff {ss : List Scope} :
    (∃ es, evaluate app ss = some es) ↔ covers app ss := by
  induction ss with
  | nil => simp [evaluate,covers]
  | cons s ss ih =>
    have split : covers app (s::ss) ↔ Supported app s ∧ covers app ss := by simp [covers]
    rw [split,← ih,all_inputs.2]
    simp [evaluate,bind,Option.bind_eq_some,pure]
    constructor
    · rintro ⟨_,q,h,es,rest,rfl⟩
      exact ⟨⟨q,h⟩,es,rest⟩
    · rintro ⟨⟨q,h⟩,es,rest⟩
      exact ⟨_,q,h,es,rest,rfl⟩

theorem evaluate_mem {ss : List Scope} {es : List Event} (ok : evaluate app ss = some es)
    (e : Event) : e ∈ es ↔ ∃ s ∈ ss, Possible app s e := by
  induction ss generalizing es with
  | nil =>
    cases ok
    simp
  | cons s ss ih =>
    simp [evaluate,bind,Option.bind_eq_some,pure] at ok
    obtain ⟨q,h,tail,ht,rfl⟩ := ok
    rw [List.mem_cons,ih ht]
    constructor
    · rintro (eq | ⟨x,mem,obs⟩)
      · exact ⟨s,by simp,(possible_iff h).mpr eq.symm⟩
      · exact ⟨x,List.mem_cons_of_mem _ mem,obs⟩
    · rintro ⟨x,mem,obs⟩
      rcases List.mem_cons.mp mem with rfl | later
      · exact .inl ((possible_iff h).mp obs).symm
      · exact .inr ⟨x,later,obs⟩

def hasValue (v : Nat) : Event → Bool
  | .returned _ x => decide (x = v)
  | _ => false

def accepted (es : List Event) : Event → Bool
  | .returned _ v => es.any (hasValue v)
  | _ => false

def batch (app : Bytes) (old new : List Scope) : Option Bool := do
  let left ← evaluate app old
  let right ← evaluate app new
  return right.all (accepted left)

theorem allows_iff {old : List Scope} {es : List Event} (ok : evaluate app old = some es)
    (v : Nat) : Allows app (· ∈ old) v ↔ es.any (hasValue v) = true := by
  rw [List.any_eq_true]
  constructor
  · rintro ⟨s,mem,p,h⟩
    exact ⟨_,(evaluate_mem ok _).mpr ⟨s,mem,h⟩,by simp [hasValue]⟩
  · rintro ⟨e,mem,h⟩
    cases e with
    | absent | version | symbol => contradiction
    | returned p x =>
      simp [hasValue] at h
      subst x
      obtain ⟨s,hit,run⟩ := (evaluate_mem ok _).mp mem
      exact ⟨s,hit,p,run⟩

theorem batch_domain {old new : List Scope} :
    (∃ b, batch app old new = some b) ↔ covers app old ∧ covers app new := by
  rw [← evaluate_iff,← evaluate_iff]
  cases h : evaluate app old <;> cases g : evaluate app new <;> simp [batch,h,g]

theorem batch_correct {old new : List Scope} {b : Bool} (ok : batch app old new = some b) :
    b = true ↔ Preserves app (· ∈ old) (· ∈ new) := by
  simp [batch,bind,Option.bind_eq_some,pure] at ok
  obtain ⟨left,l,right,r,rfl⟩ := ok
  have domain := evaluate_iff.mp ⟨_,r⟩
  rw [List.all_eq_true,preserves_iff domain]
  constructor
  · intro all s mem
    obtain ⟨q,h⟩ := all_inputs.2.mp (domain s mem)
    have ran := (possible_iff h).mpr rfl
    have passes := all _ ((evaluate_mem r _).mpr ⟨s,mem,ran⟩)
    generalize event q = e at ran passes
    cases e with
    | absent | version | symbol => contradiction
    | returned p v => exact ⟨p,v,ran,(allows_iff l _).mpr passes⟩
  · intro all e mem
    obtain ⟨s,hit,run⟩ := (evaluate_mem r _).mp mem
    obtain ⟨p,v,actual,allowed⟩ := all s hit
    obtain ⟨q,h⟩ := all_inputs.2.mp (domain s hit)
    rw [((possible_iff h).mp run).symm.trans ((possible_iff h).mp actual)]
    exact (allows_iff l _).mp allowed

end AbiLean.DsoScope
