import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardRetry

open AbiLean.HiddenContracts

/-- Whether the provider commits the failure result and whether the client's first attempt throws. -/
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

def later (p : Profile) : Int := if p.1 && p.2 then -1 else 73

def attempts (p : Profile) : Int := if !p.1 && p.2 then 2 else 1

def events (p : Profile) : List Int := [first p, later p, later p, attempts p]

def broken (p : Profile) : Bool := events p != events (false, p.2)

theorem success_control (seals : Bool) : events (seals, false) = events (false, false) := by
  cases seals <;> rfl

theorem static_reports_miss_retry : ¬ Exact (fun _ : Profile => ()) broken := by
  intro h
  cases h.same_label (false, true) (true, true) rfl

theorem first_call_misses_retry : ¬ Exact first broken := by
  intro h
  cases h.same_label (false, true) (true, true) rfl

theorem second_call_detects_retry : Exact later broken := by
  refine ⟨fun result => result == -1, ?_⟩
  intro ⟨seals, throws⟩
  cases seals <;> cases throws <;> rfl

inductive Probe
  | firstCall | secondCall
  deriving DecidableEq

def observe (p : Profile) : Probe → Int
  | .firstCall => first p
  | .secondCall => later p

def schedule : List Probe := [.secondCall]

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun results => results == [-1], ?_⟩
  intro ⟨seals, throws⟩
  cases seals <;> cases throws <;> rfl

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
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
    events p = events q ↔ representative p = representative q := by
  rcases p with ⟨s, t⟩
  rcases q with ⟨u, v⟩
  cases s <;> cases t <;> cases u <;> cases v <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, events q = events p) :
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

end AbiLean.SysvCxxGuardRetry
