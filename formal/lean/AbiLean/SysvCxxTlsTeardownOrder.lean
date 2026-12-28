import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTlsTeardownOrder

open AbiLean.HiddenContracts

/-- Registration of the left destructor and left-first initialization. -/
abbrev Profile := Bool × Bool

def released : Profile := (true, true)

def profiles : List Profile :=
  [true, false].flatMap fun r => [true, false].map fun b => (r, b)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨r, b⟩
  cases r <;> cases b <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def registrations (p : Profile) : List Nat :=
  if !p.1 then [2] else if p.2 then [1, 2] else [2, 1]

def events (p : Profile) : List Nat := (registrations p).reverse

def caseName (p : Profile) : String :=
  (if p.1 then "both" else "right-only") ++ "-" ++
    (if p.2 then "left-first" else "right-first")

def broken (p : Profile) : Bool := events p != events released

def membershipLost (p : Profile) : Bool := !(events p).contains 1

def orderReversed (p : Profile) : Bool := events p == [1, 2]

theorem static_reports_miss_membership :
    ¬ Exact (fun _ : Profile => ()) membershipLost := by
  intro h
  cases h.same_label released (false, true) rfl

theorem static_reports_miss_order : ¬ Exact (fun _ : Profile => ()) orderReversed := by
  intro h
  cases h.same_label released (true, false) rfl

inductive Probe
  | count | first
  deriving DecidableEq

def observe (p : Profile) : Probe → Nat
  | .count => (events p).length
  | .first => (events p).headD 0

def schedule : List Probe := [.count, .first]

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun traces => traces != trace schedule released, ?_⟩
  intro ⟨r, b⟩
  cases r <;> cases b <;> rfl

theorem schedule_determines_order (p q : Profile) :
    trace schedule p = trace schedule q → events p = events q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label released (true, false) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | count => cases h.same_label released (true, false) (by decide)
      | first => cases h.same_label released (false, true) (by decide)
    | cons _ _ => simp [schedule]

def representative (p : Profile) : Profile :=
  if p.1 then p else (false, true)

def representatives : List Profile := [(true, true), (true, false), (false, true)]

theorem representative_complete (p : Profile) : representative p ∈ representatives := by
  rcases p with ⟨r, b⟩
  cases r <;> cases b <;> decide

theorem representative_exact (p q : Profile) :
    events p = events q ↔ representative p = representative q := by
  rcases p with ⟨a, b⟩
  rcases q with ⟨c, d⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem minimum_representatives (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, events q = events p) :
    representatives.length ≤ qs.length := by
  have subset : representatives ⊆ qs.map representative := by
    intro p member
    obtain ⟨q, hq, same⟩ := covers p
    have fixed : representative p = p := by
      rcases p with ⟨r, b⟩
      cases r <;> cases b <;> first | rfl | exact False.elim ((by decide : _ ∉ representatives) member)
    have equal := (representative_exact q p).mp same
    exact List.mem_map.mpr ⟨q, hq, equal.trans fixed⟩
  simpa using PackIndexing.required_length representatives (qs.map representative) (by decide) subset

end AbiLean.SysvCxxTlsTeardownOrder
