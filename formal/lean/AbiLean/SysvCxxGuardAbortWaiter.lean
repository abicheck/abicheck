import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardAbortWaiter

open AbiLean.HiddenContracts

/-- Whether the provider commits the failure result and whether the initial caller throws. -/
abbrev Profile := Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun seals => [false, true].map fun throws => (seals, throws)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨seals, throws⟩
  cases seals <;> cases throws <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "seal" else "retry") ++ "-" ++ (if p.2 then "throws" else "succeeds")

def first (p : Profile) : Int := if p.2 then -1 else 73

def cached (p : Profile) : Int := if p.1 && p.2 then -1 else 73

def aborts (p : Profile) : Int := if !p.1 && p.2 then 1 else 0

/-- The waiting call acquires initialization rights exactly when the owner aborts. -/
def secondGuard (p : Profile) : Int := aborts p

def runtime (p : Profile) : List Int :=
  [first p, cached p, cached p, 1 + aborts p, secondGuard p, 0, aborts p]

def broken (p : Profile) : Bool := runtime p != runtime (false, p.2)

theorem first_and_second_guard_detect_change :
    Exact (fun p => (first p, secondGuard p)) broken := by
  refine ⟨fun (firstResult, acquired) => (firstResult == -1) && (acquired == 0), ?_⟩
  intro ⟨seals, throws⟩
  cases seals <;> cases throws <;> rfl

theorem static_reports_insufficient : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (false, true) (true, true) rfl

theorem first_call_insufficient : ¬ Exact first broken := by
  intro h
  cases h.same_label (false, true) (true, true) rfl

theorem second_guard_insufficient : ¬ Exact secondGuard broken := by
  intro h
  cases h.same_label (false, false) (true, true) rfl

inductive Probe
  | firstResult | secondResult | secondGuardResult
  deriving DecidableEq

def observe (p : Profile) : Probe → Int
  | .firstResult => first p
  | .secondResult => cached p
  | .secondGuardResult => secondGuard p

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

def schedule : List Probe := [.secondResult]

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun results => results == [-1], ?_⟩
  intro ⟨seals, throws⟩
  cases seals <;> cases throws <;> rfl

theorem minimum_schedule (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label (false, true) (true, true) rfl
  | cons _ _ => simp [schedule]

def representative (p : Profile) : Profile := if p.2 then p else (false, false)

def representatives : List Profile := [(false, false), (false, true), (true, true)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨seals, throws⟩
  cases seals <;> cases throws <;> decide

theorem representative_exact (p q : Profile) :
    runtime p = runtime q ↔ representative p = representative q := by
  rcases p with ⟨s, t⟩
  rcases q with ⟨u, v⟩
  cases s <;> cases t <;> cases u <;> cases v <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, runtime q = runtime p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨s, t⟩
      cases s <;> cases t <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxGuardAbortWaiter
