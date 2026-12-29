import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTlsLifecycle

open AbiLean.HiddenContracts

/-- Preservation of the released per-thread initialization and cleanup delivery. -/
abbrev Profile := Bool × Bool

def released : Profile := (true, true)

def profiles : List Profile :=
  [true, false].flatMap fun i => [true, false].map fun d => (i, d)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨i, d⟩
  cases i <;> cases d <;> decide

theorem profiles_unique : profiles.Nodup := by decide

inductive Probe
  | initial | exit | publicSurface | completedDestructors
  deriving DecidableEq

def native (p : Profile) : Probe → Nat
  | .initial => if p.1 then 17 else 29
  | .exit => if p.2 then 1 else 0
  | .publicSurface => 0
  | .completedDestructors => 2

def trace (qs : List Probe) (p : Profile) : List Nat := qs.map (native p)

def schedule : List Probe := [.initial, .exit]

def broken (p : Profile) : Bool := p != released

/-- The value observed by the first call isolates initialization from
    callback delivery at thread exit. -/
theorem first_return_distinguishes_initial_value :
    Exact (fun p => native p .initial) (fun p => p.1 != released.1) := by
  refine ⟨fun value => value != native released .initial, ?_⟩
  intro ⟨initial, delivery⟩
  cases initial <;> cases delivery <;> rfl

theorem first_return_does_not_distinguish_callback_delivery :
    ¬ Exact (fun p => native p .initial) broken := by
  intro observation
  cases observation.same_label released (true, false) rfl

def caseName (p : Profile) : String :=
  toString (native p .initial) ++ "-" ++ (if p.2 then "deliver" else "omit")

theorem exact_schedule : Exact (trace schedule) broken := by
  refine ⟨fun values => values != trace schedule released, ?_⟩
  intro ⟨i, d⟩
  cases i <;> cases d <;> rfl

private def changed : Probe → Profile
  | .initial => (false, true)
  | .exit => (true, false)
  | .publicSurface | .completedDestructors => released

private theorem needs_probe (qs : List Probe) (q : Probe)
    (required : q ∈ schedule) (missing : q ∉ qs) :
    ¬ Exact (trace qs) broken := by
  intro exactness
  have same : trace qs released = trace qs (changed q) := by
    apply List.map_congr_left
    intro other member
    have different : q ≠ other := fun eq => missing (eq ▸ member)
    cases q <;> cases other <;> first | rfl | exact False.elim (different rfl)
  have labels := exactness.same_label released (changed q) same
  cases q with
  | initial | exit => cases labels
  | publicSurface => exact False.elim ((by decide : Probe.publicSurface ∉ schedule) required)
  | completedDestructors =>
    exact False.elim ((by decide : Probe.completedDestructors ∉ schedule) required)

theorem public_surface_insufficient : ¬ Exact (trace [.publicSurface]) broken :=
  needs_probe [.publicSurface] .initial (by decide) (by decide)

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  have subset : schedule ⊆ qs := by
    intro q required
    by_cases member : q ∈ qs
    · exact member
    · exact False.elim (needs_probe qs q required member h)
  exact PackIndexing.required_length _ _ (by decide) subset

end AbiLean.SysvCxxTlsLifecycle
