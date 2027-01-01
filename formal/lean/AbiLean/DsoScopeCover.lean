/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeAgreement
import AbiLean.DsoAlternatives

/-!
# Small semantic representatives for an arbitrary set of scopes

A fixed caller passes the same eight bytes to every successful target.
Four-byte loads may overlap. There are at most five starting positions,
not just two aligned fields. This bound follows from the checked code and
record, independently of the number of providers or deployment choices.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoCall
open SysvAccessProjection (load32 checked)

/-- The value contract forgets supplier identity and retains the three
distinct loader rejections. -/
inductive View where
  | dependency
  | version
  | name
  | value (v : Nat)
  deriving DecidableEq, Repr

def view : Event → View
  | .absent => .dependency
  | .version => .version
  | .symbol => .name
  | .returned _ v => .value v

def Seen (app : Bytes) (s : Scope) (v : View) :=
  ∃ e, Possible app s e ∧ view e = v

def Views (app : Bytes) (xs : Choices) (v : View) :=
  ∃ s, xs s ∧ Seen app s v

variable {app : Bytes} {s : Scope} {xs ys : Choices}

theorem seen_iff {q : Reply} {v : View} (ok : inspect app s = some q) :
    Seen app s v ↔ view (event q) = v := by
  constructor
  · rintro ⟨e,h,rfl⟩
    exact congrArg view ((possible_iff ok).mp h)
  · rintro rfl
    exact ⟨_,(possible_iff ok).mpr rfl,rfl⟩

theorem value_iff {x : Nat} :
    Seen app s (.value x) ↔ ∃ p, Possible app s (.returned p x) := by
  constructor
  · rintro ⟨e,h,eq⟩
    cases e with
    | absent | version | symbol => contradiction
    | returned p v => cases eq; exact ⟨p,h⟩
  · rintro ⟨p,h⟩
    exact ⟨_,h,rfl⟩

def windows (record : Bytes) : List Nat :=
  (List.range 5).map fun i => (load32 record i).getD 0

theorem loaded_value {p : Bytes} {i : Nat} {o : Observation}
    (ok : inspect app s = some (.returned p i o)) :
    o.leaf.value ∈ windows o.leaf.record ∧ o.leaf.value < 2^32 := by
  obtain ⟨_,_,_,_,_,_,shape⟩ := returned_iff.mp ok
  have load := ((checked _ _ _ _).mp (model shape)).2
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,inside,_⟩ := shape
  constructor
  · exact List.mem_map.mpr ⟨o.leaf.off,List.mem_range.mpr (by omega),by simp [load]⟩
  · unfold load32 at load
    split at load
    · rename_i a b c d rest _
      have ha : a.toNat < 256 := a.toNat_lt_size
      have hb : b.toNat < 256 := b.toNat_lt_size
      have hc : c.toNat < 256 := c.toNat_lt_size
      have hd : d.toNat < 256 := d.toNat_lt_size
      have eq := Option.some.inj load
      omega
    · contradiction

/-- One cover works simultaneously for *all* supported scopes of this
application. Existence of a successful scope is not required. -/
theorem value_cover (app : Bytes) :
    ∃ vals : List Nat, vals.length ≤ 5 ∧ ∀ s p i o,
      inspect app s = some (.returned p i o) → o.leaf.value ∈ vals := by
  by_cases any : ∃ s p i o, inspect app s = some (.returned p i o)
  · obtain ⟨t,_,_,a,first⟩ := any
    refine ⟨windows a.leaf.record,by simp [windows],?_⟩
    intro s p i o ok
    rw [(frozen_client first ok).2.2.2.1]
    exact (loaded_value ok).1
  · exact ⟨[],by decide,fun s p i o h => (any ⟨s,p,i,o,h⟩).elim⟩

theorem view_cover (app : Bytes) :
    ∃ vs : List View, vs.length ≤ 8 ∧ ∀ s, Supported app s → ∀ v, Seen app s v → v ∈ vs := by
  obtain ⟨vals,bound,cover⟩ := value_cover app
  refine ⟨.dependency :: .version :: .name :: vals.map View.value,by simp [bound],?_⟩
  intro s dom v seen
  obtain ⟨q,ok⟩ := all_inputs.2.mp dom
  rw [← (seen_iff ok).mp seen]
  cases q with
  | absent | version | symbol => simp [view,event]
  | returned p i o => simp [view,event,cover s p i o ok]

/-- Pick an existing input for each actually realized view, without
requiring decidable membership of an arbitrary deployment set. -/
private theorem choose_views (app : Bytes) (xs : Choices) (vs : List View) :
    ∃ ss : List Scope, ss.length ≤ vs.length ∧ (∀ s ∈ ss, xs s) ∧
      ∀ v ∈ vs, Views app xs v → Views app (· ∈ ss) v := by
  induction vs with
  | nil => exact ⟨[],by simp,by simp,by simp⟩
  | cons v vs ih =>
    obtain ⟨ss,len,sub,cover⟩ := ih
    by_cases occurs : Views app xs v
    · obtain ⟨s,mem,w⟩ := occurs
      refine ⟨s::ss,by simpa using len,by simpa [mem] using sub,?_⟩
      intro u hu hit
      rcases List.mem_cons.mp hu with rfl | tail
      · exact ⟨s,List.mem_cons_self _ _,w⟩
      obtain ⟨t,ht,obs⟩ := cover u tail hit
      exact ⟨t,List.mem_cons_of_mem _ ht,obs⟩
    · refine ⟨ss,by simp; omega,sub,?_⟩
      intro u hu hit
      rcases List.mem_cons.mp hu with rfl | tail
      · exact (occurs hit).elim
      exact cover u tail hit

theorem representatives (dom : ∀ s, xs s → Supported app s) :
    ∃ ss : List Scope, ss.length ≤ 8 ∧ (∀ s ∈ ss, xs s) ∧
      ∀ v, Views app xs v ↔ Views app (· ∈ ss) v := by
  obtain ⟨vs,bound,cover⟩ := view_cover app
  obtain ⟨ss,len,sub,hits⟩ := choose_views app xs vs
  refine ⟨ss,Nat.le_trans len bound,sub,?_⟩
  intro v
  constructor
  · rintro ⟨s,mem,seen⟩
    exact hits v (cover s (dom s mem) v seen) ⟨s,mem,seen⟩
  · rintro ⟨s,mem,seen⟩
    exact ⟨s,sub s mem,seen⟩

theorem preserves_views (dom : ∀ s, ys s → Supported app s) :
    Preserves app xs ys ↔
      ∀ v, Views app ys v → ∃ x, v = .value x ∧ Views app xs (.value x) := by
  rw [preserves_iff dom]
  constructor
  · rintro all v ⟨s,mem,seen⟩
    obtain ⟨p,x,h,old,t,ht,run⟩ := all s mem
    obtain ⟨q,ok⟩ := all_inputs.2.mp (dom s mem)
    refine ⟨x,?_,old,t,value_iff.mpr ⟨ht,run⟩⟩
    exact ((seen_iff ok).mp seen).symm.trans ((seen_iff ok).mp (value_iff.mpr ⟨p,h⟩))
  · intro all s mem
    obtain ⟨q,ok⟩ := all_inputs.2.mp (dom s mem)
    obtain ⟨x,eq,t,old,seen⟩ := all _ ⟨s,mem,(seen_iff ok).mpr rfl⟩
    obtain ⟨p,h⟩ := value_iff.mp ((seen_iff ok).mpr eq)
    exact ⟨p,x,h,t,old,value_iff.mp seen⟩

/-- A finite equivalent comparison exists even for infinite scope sets.
This is not a procedure for discovering representatives of opaque sets. -/
theorem small_comparison (left : ∀ s, xs s → Supported app s)
    (right : ∀ s, ys s → Supported app s) :
    ∃ old new b, old.length ≤ 8 ∧ new.length ≤ 8 ∧
      (∀ s ∈ old, xs s) ∧ (∀ s ∈ new, ys s) ∧
      batch app old new = some b ∧ (b = true ↔ Preserves app xs ys) := by
  obtain ⟨old,len,sub,a⟩ := representatives left
  obtain ⟨new,len',sub',b⟩ := representatives right
  have l : covers app old := fun s h => left s (sub s h)
  have r : covers app new := fun s h => right s (sub' s h)
  obtain ⟨verdict,ok⟩ := batch_domain.mpr ⟨l,r⟩
  refine ⟨old,new,verdict,len,len',sub,sub',ok,?_⟩
  rw [batch_correct ok,preserves_views r,preserves_views right]
  simp only [a,b]

end AbiLean.DsoScope
