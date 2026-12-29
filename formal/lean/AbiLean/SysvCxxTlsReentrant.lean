import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTlsReentrant

open AbiLean.HiddenContracts

/-- Access to the child in the parent destructor, and initialization before exit. -/
abbrev Profile := Bool × Bool

def released : Profile := (true, false)

def profiles : List Profile :=
  [true, false].flatMap fun s => [false, true].map fun w => (s, w)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨s, w⟩
  cases s <;> cases w <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "spawn" else "skip") ++ "-" ++ (if p.2 then "warm" else "cold")

def appendedDuringParent (p : Profile) : Bool := p.1 && !p.2

/-- Pending cleanup after popping the parent. A child initialized by that
    destructor joins the top of the pending cleanup stack. -/
def pendingAfterParent (p : Profile) : List Nat :=
  let pending := if p.2 then [1, 3] else [1]
  if appendedDuringParent p then 3 :: pending else pending

/-- The parent emits entry (2) and exit (4). The child constructor emits 5
    when first reached and its destructor emits 3. The base destructor emits 1. -/
def events (p : Profile) : List Nat :=
  (if p.2 then [5] else []) ++ [2] ++
    (if appendedDuringParent p then [5] else []) ++ [4] ++ pendingAfterParent p

theorem reentrant_child_runs_after_parent_and_before_base :
    events released = [2, 5, 4, 3, 1] := rfl

def lostChild (p : Profile) : Bool := !(events p).contains 3

def orderChanged (p : Profile) : Bool := pendingAfterParent p == [1, 3]

def broken (p : Profile) : Bool := events p != events released

theorem unchanged_declarations_miss_child :
    ¬ Exact (fun _ : Profile => ()) lostChild := by
  intro h
  cases h.same_label released (false, false) rfl

theorem unchanged_declarations_miss_order :
    ¬ Exact (fun _ : Profile => ()) orderChanged := by
  intro h
  cases h.same_label released (true, true) rfl

/-- The source replay splits events between initialization and thread exit. -/
def buildCallbackSchedule (p : Profile) : List Nat × List Nat :=
  let beginning := if p.2 then [5] else []
  (beginning, (events p).drop beginning.length)

theorem build_callback_schedule_determines_break :
    Exact buildCallbackSchedule broken := by
  refine ⟨fun observation => observation != buildCallbackSchedule released, ?_⟩
  intro ⟨s, w⟩
  cases s <;> cases w <;> decide

inductive Probe
  | childRan | initializedBeforeExit
  deriving DecidableEq

def observe (p : Profile) : Probe → Bool
  | .childRan => (events p).contains 3
  | .initializedBeforeExit => p.2

def schedule : List Probe := [.childRan, .initializedBeforeExit]

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun observed => observed != trace schedule released, ?_⟩
  intro ⟨s, w⟩
  cases s <;> cases w <;> rfl

theorem schedule_determines_trace (p q : Profile) :
    trace schedule p = trace schedule q → events p = events q := by
  rcases p with ⟨s, w⟩
  rcases q with ⟨t, x⟩
  cases s <;> cases w <;> cases t <;> cases x <;> decide

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label released (false, false) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | childRan => cases h.same_label released (true, true) (by decide)
      | initializedBeforeExit => cases h.same_label released (false, false) (by decide)
    | cons _ _ => simp [schedule]

def representative (p : Profile) : Profile := if p.2 then (true, true) else p

def representatives : List Profile := [(true, false), (true, true), (false, false)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨s, w⟩
  cases s <;> cases w <;> decide

theorem representative_exact (p q : Profile) :
    events p = events q ↔ representative p = representative q := by
  rcases p with ⟨s, w⟩
  rcases q with ⟨t, x⟩
  cases s <;> cases w <;> cases t <;> cases x <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, events q = events p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨s, w⟩
      cases s <;> cases w <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxTlsReentrant
