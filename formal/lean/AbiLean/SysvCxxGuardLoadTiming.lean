import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardLoadTiming

open AbiLean.HiddenContracts

inductive Timing
  | early | between | late
  deriving DecidableEq

def timings : List Timing := [.early, .between, .late]

def Timing.label : Timing → String
  | .early => "early"
  | .between => "between"
  | .late => "late"

def Timing.priorRelocations : Timing → Nat
  | .early => 0
  | .between => 2
  | .late => 4

/-- Exposed seeded guard and storage, global third load, its timing, and right called first. -/
abbrev Profile := Bool × Bool × Timing × Bool

def profiles : List Profile :=
  [false, true].flatMap fun exposed => [false, true].flatMap fun visible =>
    timings.flatMap fun t => [false, true].map fun r => (exposed, visible, t, r)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨e, v, t, r⟩
  cases e <;> cases v <;> cases t <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "exposed" else "hidden") ++ (if p.2.1 then "-global-" else "-local-") ++
    p.2.2.1.label ++ (if p.2.2.2 then "-right-first" else "-left-first")

def leftPreempted (p : Profile) : Bool := p.1 && p.2.1 && p.2.2.1 == .early

def rightPreempted (p : Profile) : Bool := p.1 && p.2.1 && p.2.2.1 != .late

def leftResult (p : Profile) : Nat := if leftPreempted p then 41 else 17

def rightResult (p : Profile) : Nat := if rightPreempted p then 41 else 29

def asNat (b : Bool) : Nat := if b then 1 else 0

def runtime (p : Profile) : List Nat :=
  let shared := asNat (leftPreempted p && rightPreempted p)
  let first := if p.2.2.2 then rightResult p else leftResult p
  let second := if p.2.2.2 then leftResult p else rightResult p
  let leftOwner := if leftPreempted p then 2 else 0
  let rightOwner := if rightPreempted p then 2 else 1
  let firstOwner := if p.2.2.2 then rightOwner else leftOwner
  let secondOwner := if p.2.2.2 then leftOwner else rightOwner
  let firstAttempts := asNat (if p.2.2.2 then !rightPreempted p else !leftPreempted p)
  let secondAttempts := asNat (if p.2.2.2 then !leftPreempted p else !rightPreempted p)
  [asNat p.2.1, 0, shared, first, first, second, firstAttempts, secondAttempts,
    firstOwner, secondOwner, shared, firstOwner, secondOwner, p.2.2.1.priorRelocations]

def released (p : Profile) : Profile := (false, p.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

def added (p : Profile) : Bool := p.1

theorem late_preserves_runtime (exposed visible rightFirst : Bool) :
    runtime (exposed, visible, .late, rightFirst) = runtime (false, visible, .late, rightFirst) := by
  cases exposed <;> cases visible <;> cases rightFirst <;> rfl

theorem between_changes_only_right_ownership (rightFirst : Bool) :
    leftPreempted (true, true, .between, rightFirst) = false ∧
    rightPreempted (true, true, .between, rightFirst) = true := by
  cases rightFirst <;> decide

theorem findings_and_visibility_insufficient :
    ¬ Exact (fun p => (added p, p.2.1)) broken := by
  intro h
  cases h.same_label (true, true, .early, false) (true, true, .late, false) rfl

theorem findings_visibility_and_timing_suffice :
    Exact (fun p => (added p, p.2.1, p.2.2.1)) broken := by
  refine ⟨fun (exposed, visible, t) => exposed && visible && t != .late, ?_⟩
  intro ⟨e, v, t, r⟩
  cases e <;> cases v <;> cases t <;> cases r <;> rfl

theorem left_result_insufficient : ¬ Exact leftResult broken := by
  intro h
  cases h.same_label (false, true, .between, false) (true, true, .between, false) rfl

inductive Probe
  | leftResult | rightResult
  deriving DecidableEq

def observe (p : Profile) : Probe → Nat
  | .leftResult => leftResult p
  | .rightResult => rightResult p

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

def schedule : List Probe := [.rightResult]

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun observed => observed == [41], ?_⟩
  intro ⟨e, v, t, r⟩
  cases e <;> cases v <;> cases t <;> cases r <;> rfl

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label (false, true, .between, false) (true, true, .between, false) rfl
  | cons _ _ => simp [schedule]

def joint (p : Profile) : Bool × List Nat := (added p, runtime p)

def representative (p : Profile) : Profile :=
  if leftPreempted p then (true, true, .early, false) else p

def representatives : List Profile := profiles.filter fun p => decide (representative p = p)

theorem representatives_count : representatives.length = 23 := by decide

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨e, v, t, r⟩
  cases e <;> cases v <;> cases t <;> cases r <;> decide

theorem representative_preserves_compatibility (p : Profile) :
    broken (representative p) = broken p := by
  rcases p with ⟨e, v, t, r⟩
  cases e <;> cases v <;> cases t <;> cases r <;> rfl

theorem representative_exact (p q : Profile) :
    joint p = joint q ↔ representative p = representative q := by
  rcases p with ⟨e, v, t, r⟩
  rcases q with ⟨a, b, u, d⟩
  cases e <;> cases v <;> cases t <;> cases r <;>
    cases a <;> cases b <;> cases u <;> cases d <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint q = joint p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := of_decide_eq_true (List.mem_filter.mp member).2
    exact List.mem_map.mpr ⟨q, hq, ((representative_exact q p).mp same).trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardLoadTiming
