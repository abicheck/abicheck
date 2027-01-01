/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeRun

/-!
# Two contracts for the same versioned import

Binding alone is meaningful even if the implementation is not a supported
reader. The second contract additionally promises the original EAX for
the fixed client at every permitted bias and initial register assignment.
A change of provider by itself need not violate either contract.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoCall
open SysvBoundary (Slot)

variable {app : Bytes} {s old : Scope} {expected : Nat} {q : Reply} {k : Slot}

inductive Rejection (app : Bytes) (s : Scope) : Slot → Prop
  | dependency (absent : Resolution app s .absent) : Rejection app s .dependency
  | version (bad : Resolution app s .version) : Rejection app s .versionAdmission
  | symbol (miss : Resolution app s .symbol) : Rejection app s .name

def linkSlots : List Slot := [.dependency,.versionAdmission,.name]
def slots : List Slot := linkSlots ++ [.result]

theorem sizes : linkSlots.length = 3 ∧ slots.length = 4 ∧ slots.Nodup := by decide

theorem Rejection.excludes (h : Rejection app s k) : ¬ Bindable app s := by
  rintro ⟨_,_,_,bound⟩
  cases h with
  | dependency reject | version reject | symbol reject => cases reject.unique bound

/-- For all fully specified lookup instances. No restriction on the
callee's code or success of its execution is needed for this theorem. -/
theorem binding_complete (valid : ∃ r, Resolution app s r) :
    ¬ Bindable app s ↔ ∃ k ∈ linkSlots, Rejection app s k := by
  constructor
  · intro bad
    obtain ⟨r,res⟩ := valid
    cases r with
    | absent => exact ⟨_,by decide,.dependency res⟩
    | version => exact ⟨_,by decide,.version res⟩
    | symbol => exact ⟨_,by decide,.symbol res⟩
    | bound c n w => exact (bad ⟨c,n,w,res⟩).elim
  · rintro ⟨_,_,reject⟩
    exact reject.excludes

/-- The old implementation can be replaced by a different file with the
same result. This contract does not promise the provider's identity. -/
def Keeps (app : Bytes) (s : Scope) (expected : Nat) : Prop :=
  ∀ b, Bias b → ∀ di ax, ∃ provider, Observes app s b di ax (.returned provider expected)

def Possible (app : Bytes) (s : Scope) (e : Event) : Prop :=
  ∃ b di ax, Bias b ∧ Observes app s b di ax e

private theorem example_bias : Bias 0x500000 := by unfold Bias; decide

theorem possible_iff {e : Event} (ok : inspect app s = some q) :
    Possible app s e ↔ event q = e := by
  constructor
  · rintro ⟨_,_,_,hb,h⟩
    exact (realizes ok hb).unique h
  · rintro rfl
    exact ⟨_,0,0,example_bias,realizes ok example_bias⟩

theorem keeps_iff (ok : inspect app s = some q) :
    Keeps app s expected ↔ ∃ provider, event q = .returned provider expected := by
  constructor
  · intro kept
    obtain ⟨p,run⟩ := kept _ example_bias 0 0
    exact ⟨p,(realizes ok example_bias).unique run⟩
  · rintro ⟨p,eq⟩ b hb di ax
    exact ⟨p,eq ▸ realizes ok hb⟩

/-- A witness consists either of the failing lookup condition, or of
one finite run with a wrong register at the client's continuation. -/
inductive Witness (app : Bytes) (s : Scope) (expected : Nat) : Slot → Prop
  | rejected {k} (why : Rejection app s k) : Witness app s expected k
  | wrong {p actual} (ran : Possible app s (.returned p actual)) (ne : actual ≠ expected) :
      Witness app s expected .result

def diagnose (expected : Nat) : Event → Option Slot
  | .absent => some .dependency
  | .version => some .versionAdmission
  | .symbol => some .name
  | .returned _ value => if value = expected then none else some .result

theorem witness_iff (ok : inspect app s = some q) :
    Witness app s expected k ↔ diagnose expected (event q) = some k := by
  constructor
  · intro h
    cases h with
    | wrong ran ne => rw [(possible_iff ok).mp ran]; exact if_neg ne
    | rejected reject =>
      have same {e} (run : Observes app s 0x500000 0 0 e) : event q = e :=
        (realizes ok example_bias).unique run
      cases reject with
      | dependency miss => rw [same (.absent miss)]; rfl
      | version bad => rw [same (.version bad)]; rfl
      | symbol miss => rw [same (.symbol miss)]; rfl
  · intro h
    have run : Observes app s 0x500000 0 0 (event q) := realizes ok example_bias
    generalize event q = e at run h
    cases run with
    | absent miss => cases h; exact .rejected (.dependency miss)
    | version bad => cases h; exact .rejected (.version bad)
    | symbol miss => cases h; exact .rejected (.symbol miss)
    | @returned c n w arg actual res steps =>
      by_cases eq : actual = expected
      · simp [diagnose,eq] at h
      simp [diagnose,eq] at h
      subst k
      exact .wrong ⟨_,_,_,example_bias,.returned res steps⟩ eq

theorem witness_excludes (h : Witness app s expected k) : ¬ Keeps app s expected := by
  intro kept
  cases h with
  | rejected why =>
    obtain ⟨p,run⟩ := kept _ example_bias 0 0
    cases run with
    | returned res _ => exact why.excludes ⟨_,_,_,res⟩
  | wrong ran ne =>
    obtain ⟨b,di,ax,hb,run⟩ := ran
    obtain ⟨_,other⟩ := kept b hb di ax
    exact ne (Event.returned.inj (run.unique other)).2

theorem failure_iff (profile : Profile app s) :
    ¬ Keeps app s expected ↔
    ∃ k ∈ slots, Witness app s expected k ∧ ∀ j, Witness app s expected j → j = k := by
  obtain ⟨q,ok⟩ := profile_iff.mp profile
  constructor
  · intro broken
    have found : ∃ k ∈ slots, diagnose expected (event q) = some k := by
      rw [keeps_iff ok] at broken
      cases eq : event q with
      | absent => exact ⟨.dependency,by decide,rfl⟩
      | version => exact ⟨.versionAdmission,by decide,rfl⟩
      | symbol => exact ⟨.name,by decide,rfl⟩
      | returned p v =>
        have diff : v ≠ expected := fun same => broken ⟨p,same ▸ eq⟩
        exact ⟨.result,by decide,if_neg diff⟩
    obtain ⟨k,mem,h⟩ := found
    exact ⟨k,mem,(witness_iff ok).mpr h,fun _ w =>
      Option.some.inj (((witness_iff ok).mp w).symm.trans h)⟩
  · rintro ⟨_,_,h,_⟩
    exact witness_excludes h

/-- Both sides may use different search orders and different loaded
objects. Only the bytes of the application have to be identical.
The baseline comes from an actual run of the independent semantics. -/
theorem replacement_complete {provider : Bytes} (prior : Profile app old)
    (run : Possible app old (.returned provider expected)) (profile : Profile app s) :
    Keeps app old expected ∧
    (¬ Keeps app s expected ↔
      ∃ k ∈ slots, Witness app s expected k ∧ ∀ j, Witness app s expected j → j = k) := by
  obtain ⟨q,ok⟩ := profile_iff.mp prior
  exact ⟨(keeps_iff ok).mpr ⟨provider,(possible_iff ok).mp run⟩,failure_iff profile⟩

end AbiLean.DsoScope
