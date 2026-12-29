import AbiLean.HiddenContracts

namespace AbiLean.SysvCxxTlsDlclose

open AbiLean.HiddenContracts

/-- Registration of the C++ thread destructor and DF_1_NODELETE. -/
abbrev Profile := Bool × Bool

def released : Profile := (true, false)

def profiles : List Profile :=
  [true, false].flatMap fun r => [false, true].map fun n => (r, n)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨r, n⟩
  cases r <;> cases n <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def heldAfterClose (p : Profile) : Bool := p.1 || p.2

/-- The event digits are 1 for thread cleanup and 2 for the DSO finalizer. -/
def runtime (p : Profile) : List Nat :=
  let held := if heldAfterClose p then 1 else 0
  let closed := if heldAfterClose p then 0 else 2
  let joined := if p.1 then 1 else closed
  let probed := if p.2 || !p.1 then joined else 12
  [held, closed, joined, held, probed, if p.2 then 1 else 0]

def caseName (p : Profile) : String :=
  (if p.1 then "registered" else "skipped") ++ "-" ++
    (if p.2 then "nodelete" else "unloadable")

inductive Probe
  | heldAfterClose | threadCleanup | mappedAfterFinalClose
  deriving DecidableEq

def native (p : Profile) : Probe → Bool
  | .heldAfterClose => heldAfterClose p
  | .threadCleanup => p.1
  | .mappedAfterFinalClose => p.2

def broken (p : Profile) : Bool := p != released

def schedule : List Probe := [.threadCleanup, .mappedAfterFinalClose]

def trace (qs : List Probe) (p : Profile) : List Bool := qs.map (native p)

theorem l0_exact_for_permanent_retention :
    Exact (fun p : Profile => p.2) (fun p => native p .mappedAfterFinalClose) :=
  ⟨id, fun _ => rfl⟩

theorem l0_insufficient_for_tls_hold :
    ¬ Exact (fun p : Profile => p.2) heldAfterClose := by
  intro h
  cases h.same_label (true, false) (false, false) rfl

theorem exact_schedule : Exact (trace schedule) broken := by
  refine ⟨fun values => values != trace schedule released, ?_⟩
  intro ⟨r, n⟩
  cases r <;> cases n <;> rfl

theorem schedule_determines_order (p q : Profile) :
    trace schedule p = trace schedule q → runtime p = runtime q := by
  rcases p with ⟨r, n⟩
  rcases q with ⟨s, m⟩
  cases r <;> cases n <;> cases s <;> cases m <;> decide

theorem runtime_distinguishes_profiles (p q : Profile) :
    runtime p = runtime q → p = q := by
  rcases p with ⟨r, n⟩
  rcases q with ⟨s, m⟩
  cases r <;> cases n <;> cases s <;> cases m <;> decide

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label released (false, false) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | heldAfterClose | threadCleanup =>
        cases h.same_label released (true, true) (by decide)
      | mappedAfterFinalClose =>
        cases h.same_label released (false, false) (by decide)
    | cons _ _ => simp [schedule]

end AbiLean.SysvCxxTlsDlclose
