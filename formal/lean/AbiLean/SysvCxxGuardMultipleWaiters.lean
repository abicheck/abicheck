import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardMultipleWaiters

open AbiLean.HiddenContracts

inductive Failures
  | zero | one | two
  deriving DecidableEq

def failures : List Failures := [.zero, .one, .two]

def Failures.count : Failures → Nat
  | .zero => 0
  | .one => 1
  | .two => 2

/-- The guard policy and the bounded number of initial throws. -/
abbrev Profile := Bool × Failures

def profiles : List Profile :=
  [false, true].flatMap fun seals => failures.map fun n => (seals, n)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨seals, n⟩
  cases seals <;> cases n <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "seal" else "retry") ++ "-" ++ toString p.2.count ++ "-failures"

def first (p : Profile) : Int := if p.2 == .zero then 73 else -1

def later (p : Profile) : Int := if p.1 && p.2 != .zero then -1 else 73

def aborts (p : Profile) : Int := if p.1 then 0 else Int.ofNat p.2.count

def readerAssignments (p : Profile) : (Int × Int) × (Int × Int) :=
  if p.2 == .zero then ((73, 0), (73, 0))
  else if p.1 then ((-1, 0), (-1, 0))
  else if p.2 == .one then ((73, 1), (73, 0))
  else ((73, 1), (-1, 1))

/-- Sort by return value, then by the real guard acquisition result, keeping the pairs. -/
def normalize (a b : Int × Int) : Int × Int × Int × Int :=
  if a.1 < b.1 ∨ (a.1 = b.1 ∧ a.2 ≤ b.2) then (a.1, a.2, b.1, b.2)
  else (b.1, b.2, a.1, a.2)

def readers (p : Profile) : Int × Int × Int × Int :=
  let (a, b) := readerAssignments p
  normalize a b

theorem reader_assignment_swap_preserves_observation (p : Profile) :
    normalize (readerAssignments p).2 (readerAssignments p).1 = readers p := by
  rcases p with ⟨seals, n⟩
  cases seals <;> cases n <;> decide

def runtime (p : Profile) : List Int :=
  let (lo, loGuard, hi, hiGuard) := readers p
  [first p, lo, loGuard, hi, hiGuard, later p, 1 + aborts p, aborts p, 2]

def broken (p : Profile) : Bool := runtime p != runtime (false, p.2)

theorem repeated_abort_hands_off_initialization_twice :
    runtime (false, .two) = [-1, -1, 1, 73, 1, 73, 3, 2, 2] := rfl

theorem static_reports_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (false, .two) (true, .two) rfl

theorem a_negative_reader_result_insufficient :
    ¬ Exact (fun p => (readers p).1) broken := by
  intro h
  cases h.same_label (false, .two) (true, .two) rfl

inductive Probe
  | firstResult | lowerReaderResult | upperReaderResult | laterResult
  deriving DecidableEq

def observe (p : Profile) : Probe → Int
  | .firstResult => first p
  | .lowerReaderResult => (readers p).1
  | .upperReaderResult => (readers p).2.2.1
  | .laterResult => later p

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

def schedule : List Probe := [.laterResult]

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun rs => rs == [-1], ?_⟩
  intro ⟨seals, n⟩
  cases seals <;> cases n <;> rfl

theorem minimum_schedule (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label (false, .two) (true, .two) rfl
  | cons _ _ => simp [schedule]

def representative (p : Profile) : Profile :=
  if p.2 == .zero then (false, .zero) else if p.1 then (true, .one) else p

def representatives : List Profile := [(false, .zero), (false, .one), (false, .two), (true, .one)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨seals, n⟩
  cases seals <;> cases n <;> decide

theorem representative_exact (p q : Profile) :
    runtime p = runtime q ↔ representative p = representative q := by
  rcases p with ⟨s, n⟩
  rcases q with ⟨t, m⟩
  cases s <;> cases n <;> cases t <;> cases m <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, runtime q = runtime p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨s, n⟩
      cases s <;> cases n <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardMultipleWaiters
