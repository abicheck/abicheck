import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvElfStorage

open AbiLean.HiddenContracts

/-- Retention of TLS storage, 64-byte size and 64-byte object alignment. -/
abbrev Profile := Bool × Bool × Bool

inductive Probe
  | storage | extent | alignment | segmentAlignment
  deriving DecidableEq

def released : Profile := (true, true, true)

def profiles : List Profile :=
  [true, false].flatMap fun k => [true, false].flatMap fun s =>
    [true, false].map fun a => (k, s, a)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨k, s, a⟩
  cases k <;> cases s <;> cases a <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def native (p : Profile) : Probe → Nat
  | .storage => if p.1 then 1 else 0
  | .extent => if p.2.1 then 64 else 32
  | .alignment => if p.2.2 then 0 else 16
  | .segmentAlignment => 64

def schedule : List Probe := [.storage, .extent, .alignment]

def confirmedBinarySchedule : List Probe := [.storage, .extent, .segmentAlignment]

def trace (qs : List Probe) (p : Profile) : List Nat := qs.map (native p)

def broken (p : Profile) : Bool := p != released

def caseName (p : Profile) : String :=
  (if p.1 then "tls" else "object") ++ "-" ++ toString (native p .extent) ++
    "-" ++ (if p.2.2 then "64" else "16")

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun values => values != trace schedule released, ?_⟩
  intro ⟨k, s, a⟩
  cases k <;> cases s <;> cases a <;> rfl

theorem schedule_distinguishes_profiles (p q : Profile) :
    trace schedule p = trace schedule q → p = q := by
  rcases p with ⟨k, s, a⟩
  rcases q with ⟨l, t, b⟩
  cases k <;> cases s <;> cases a <;> cases l <;> cases t <;> cases b <;> decide

private def changed : Probe → Profile
  | .storage => (false, true, true)
  | .extent => (true, false, true)
  | .alignment => (true, true, false)
  | .segmentAlignment => released

private theorem needs_probe (qs : List Probe) (q : Probe)
    (required : q ∈ schedule) (missing : q ∉ qs) : ¬ Exact (trace qs) broken := by
  intro exactness
  have same : trace qs released = trace qs (changed q) := by
    apply List.map_congr_left
    intro other member
    have different : q ≠ other := fun eq => missing (eq ▸ member)
    cases q <;> cases other <;> first | rfl | exact False.elim (different rfl)
  have labels := exactness.same_label released (changed q) same
  cases q with
  | storage | extent | alignment => cases labels
  | segmentAlignment => exact False.elim ((by decide : Probe.segmentAlignment ∉ schedule) required)

theorem binary_cannot_classify : ¬ Exact (trace confirmedBinarySchedule) broken :=
  needs_probe confirmedBinarySchedule .alignment (by decide) (by decide)

/-- A placement-only edit and a guarantee change have the same old and new
    addresses. They differ in whether the old declaration promised 64 bytes. -/
def addressReduction (_declaredBreak : Bool) : Nat × Nat := (64, 16)

theorem binary_hint_cannot_classify : ¬ Exact addressReduction id := by
  intro exactness
  cases exactness.same_label true false rfl

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  have subset : schedule ⊆ qs := by
    intro q required
    by_cases member : q ∈ qs
    · exact member
    · exact False.elim (needs_probe qs q required member h)
  exact PackIndexing.required_length _ _ (by decide) subset

/-- When the diagnostic projection distinguishes the profiles, a replay
    retaining every diagnostic class must compare every profile. -/
theorem diagnostic_schedule_minimum {D : Type} (diagnostics : Profile → D)
    (distinguishes : ∀ p q, diagnostics p = diagnostics q → p = q)
    (representatives : List Profile)
    (covers : ∀ p, ∃ q ∈ representatives, diagnostics q = diagnostics p) :
    profiles.length ≤ representatives.length := by
  have subset : profiles ⊆ representatives := by
    intro p _
    obtain ⟨q, hq, same⟩ := covers p
    have equal := distinguishes q p same
    exact equal ▸ hq
  exact PackIndexing.required_length _ _ profiles_unique subset

end AbiLean.SysvElfStorage
