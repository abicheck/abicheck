import AbiLean.HiddenContracts

/- Two non-virtual target branches of an Itanium RTTI cross-cast. Existing
   successful casts are promised. Newly successful casts are permitted. -/
namespace AbiLean.SysvCxxCasts

open AbiLean.HiddenContracts

inductive Access
  | neither | left | right | both
  deriving DecidableEq

inductive Probe
  | left | right | completeObject
  deriving DecidableEq

abbrev Edit := Access × Access

def value : Probe → Access → Nat
  | .left, .left | .left, .both => 11
  | .right, .right | .right, .both => 22
  | .completeObject, _ => 1
  | _, _ => 0

def observe (probes : List Probe) (e : Edit) : List (Nat × Nat) :=
  probes.map fun probe => (value probe e.1, value probe e.2)

def lost (p : Probe) (old new : Access) : Bool :=
  value p old > 0 && value p new == 0

def broken (e : Edit) : Bool :=
  lost .left e.1 e.2 || lost .right e.1 e.2

/-- L2 reports declarations that lose a public path. This proves what the
    finding identifies, independently of the default release-gate severity. -/
def declaredFindings (e : Edit) : Bool × Bool :=
  (lost .left e.1 e.2, lost .right e.1 e.2)

theorem declared_findings_exact : Exact declaredFindings broken :=
  ⟨fun p => p.1 || p.2, fun _ => rfl⟩

/-- Hidden factory replacements report the new dependency as a source risk. -/
def dependencyFinding (e : Edit) : Option Access :=
  if e.1 = e.2 then none else some e.2

theorem dependency_finding_insufficient : ¬ Exact dependencyFinding broken := by
  intro exactness
  cases exactness.same_label (.neither, .left) (.both, .left) rfl

def schedule : List Probe := [.left, .right]

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun observations => observations.any fun (a, b) => a > 0 && b == 0, ?_⟩
  intro ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem needs_left (probes : List Probe) (missing : .left ∉ probes) :
    ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (.both, .both) = observe probes (.both, .right) := by
    apply List.map_congr_left
    intro probe member
    cases probe with
    | left => exact False.elim (missing member)
    | right | completeObject => rfl
  cases exactness.same_label (.both, .both) (.both, .right) same

theorem needs_right (probes : List Probe) (missing : .right ∉ probes) :
    ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (.both, .both) = observe probes (.both, .left) := by
    apply List.map_congr_left
    intro probe member
    cases probe with
    | right => exact False.elim (missing member)
    | left | completeObject => rfl
  cases exactness.same_label (.both, .both) (.both, .left) same

theorem minimum (probes : List Probe) (exactness : Exact (observe probes) broken) :
    schedule.length ≤ probes.length := by
  cases probes with
  | nil => exact False.elim (needs_left [] (by simp) exactness)
  | cons head rest =>
    cases rest with
    | nil =>
      cases head with
      | left => exact False.elim (needs_right [.left] (by decide) exactness)
      | right => exact False.elim (needs_left [.right] (by decide) exactness)
      | completeObject => exact False.elim (needs_left [.completeObject] (by decide) exactness)
    | cons _ _ => simp [schedule]

def layouts : List Access := [.neither, .left, .right, .both]

def edits : List Edit := layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide

theorem loss_count : (edits.filter broken).length = 7 := by decide

def mask : Access → Nat
  | .neither => 0
  | .left => 1
  | .right => 2
  | .both => 3

end AbiLean.SysvCxxCasts
