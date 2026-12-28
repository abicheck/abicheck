import AbiLean.PackIndexing

namespace AbiLean.SysvCxxTlsHookVersions

inductive Provider
  | releasedDefault
  | newDefault
  | missingBinding
  | missingNode
  deriving DecidableEq

open Provider

def providers : List Provider :=
  [releasedDefault, newDefault, missingBinding, missingNode]

theorem complete (p : Provider) : p ∈ providers := by
  cases p <;> decide

theorem unique : providers.Nodup := by decide

def caseName : Provider → String
  | releasedDefault => "released-default"
  | newDefault => "new-default-retained"
  | missingBinding => "legacy-binding-removed"
  | missingNode => "legacy-node-removed"

inductive Probe
  | required | weak | default
  deriving DecidableEq

/-- Value, or rejection before main with the corresponding glibc exit code. -/
abbrev Observation := Bool × Nat

def observe (p : Provider) : Probe → Observation
  | .required =>
    match p with
    | missingBinding => (false, 127)
    | missingNode => (false, 1)
    | _ => (true, 83)
  | .weak =>
    match p with
    | missingBinding => (true, 0)
    | missingNode => (false, 1)
    | _ => (true, 83)
  | .default => (true, if p = releasedDefault then 83 else 97)

def trace (qs : List Probe) (p : Provider) := qs.map (observe p)

def schedule : List Probe := [.weak, .default]

def Distinguishes (qs : List Probe) : Prop :=
  ∀ p q, trace qs p = trace qs q → p = q

theorem schedule_distinguishes : Distinguishes schedule := by
  intro p q
  cases p <;> cases q <;> decide

theorem schedule_minimum (qs : List Probe) (h : Distinguishes qs) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h releasedDefault newDefault rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | required | weak => cases h releasedDefault newDefault (by decide)
      | default => cases h newDefault missingBinding (by decide)
    | cons _ _ => simp [schedule]

/-- The normalized L0 findings: default changed, binding lost, node lost. -/
def diagnostics (p : Provider) : Bool × Bool × Bool :=
  (p != releasedDefault, p == missingBinding || p == missingNode, p == missingNode)

theorem diagnostics_distinguish (p q : Provider) :
    diagnostics p = diagnostics q → p = q := by
  cases p <;> cases q <;> decide

theorem diagnostic_schedule_minimum (qs : List Provider)
    (covers : ∀ p, ∃ q ∈ qs, diagnostics p = diagnostics q) :
    providers.length ≤ qs.length := by
  have subset : providers ⊆ qs := by
    intro p _
    obtain ⟨q, hq, same⟩ := covers p
    have equal := diagnostics_distinguish p q same
    exact equal.symm ▸ hq
  exact PackIndexing.required_length providers qs unique subset

end AbiLean.SysvCxxTlsHookVersions
