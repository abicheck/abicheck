import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxDestructors

open AbiLean.HiddenContracts

inductive Variant
  | deleting | complete | base
  deriving DecidableEq

abbrev Exports := Bool × Bool × Bool

def visibility : List Exports :=
  [false, true].flatMap fun b => [false, true].flatMap fun c =>
    [false, true].map fun d => (d, c, b)

theorem visibility_complete (e : Exports) : e ∈ visibility := by
  rcases e with ⟨a, b, c⟩
  cases a <;> cases b <;> cases c <;> decide

theorem visibility_unique : visibility.Nodup := by decide

def maskNumber (e : Exports) : Nat :=
  (if e.1 then 1 else 0) + (if e.2.1 then 2 else 0) + (if e.2.2 then 4 else 0)

def available (e : Exports) : Variant → Bool
  | .deleting => e.1
  | .complete => e.2.1
  | .base => e.2.2

def symbolSchedule : List Variant := [.deleting, .complete, .base]

def lookup (qs : List Variant) (e : Exports) : List Bool := qs.map (available e)

def lostExport (e : Exports) : Bool := !(e.1 && e.2.1 && e.2.2)

theorem lookup_detects : Exact (lookup symbolSchedule) lostExport := by
  refine ⟨fun flags => flags.any Bool.not, ?_⟩
  intro ⟨a, b, c⟩
  cases a <;> cases b <;> cases c <;> rfl

theorem lookup_injective (left right : Exports) :
    lookup symbolSchedule left = lookup symbolSchedule right → left = right := by
  rcases left with ⟨a, b, c⟩
  rcases right with ⟨d, e, f⟩
  cases a <;> cases b <;> cases c <;> cases d <;> cases e <;> cases f <;> decide

private def allExports : Exports := (true, true, true)

private def missingExport : Variant → Exports
  | .deleting => (false, true, true)
  | .complete => (true, false, true)
  | .base => (true, true, false)

private theorem lookup_needs (qs : List Variant) (v : Variant) (missing : v ∉ qs) :
    ¬ Exact (lookup qs) lostExport := by
  intro exactness
  have same : lookup qs allExports = lookup qs (missingExport v) := by
    apply List.map_congr_left
    intro q member
    have different : v ≠ q := fun eq => missing (eq ▸ member)
    cases v <;> cases q <;> first | rfl | exact False.elim (different rfl)
  have labels := exactness.same_label allExports (missingExport v) same
  cases v <;> cases labels

theorem lookup_minimum (qs : List Variant) (exactness : Exact (lookup qs) lostExport) :
    symbolSchedule.length ≤ qs.length := by
  have subset : symbolSchedule ⊆ qs := by
    intro v _
    by_cases member : v ∈ qs
    · exact member
    · exact False.elim (lookup_needs qs v member exactness)
  exact PackIndexing.required_length _ _ (by decide) subset

abbrev Policy := Bool × Bool
abbrev Edit := Policy × Policy

inductive Probe
  | placement | owned | leaf | size
  deriving DecidableEq

def policies : List Policy := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := policies.flatMap fun old => policies.map fun new => (old, new)

theorem policies_complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨o, d⟩, ⟨p, q⟩⟩
  cases o <;> cases d <;> cases p <;> cases q <;> decide

theorem policies_unique : edits.Nodup := by decide

def trace (p : Policy) : Probe → Nat
  | .placement => if p.1 then 21 else 321
  | .owned => if p.2 then 3215 else 3214
  | .leaf => if p.2 then 83215 else 83214
  | .size => 24

def broken (e : Edit) : Bool := e.1 != e.2

def observe (qs : List Probe) (e : Edit) : List (Nat × Nat) :=
  qs.map fun q => (trace e.1 q, trace e.2 q)

def schedule : List Probe := [.placement, .owned]

theorem traces_detect : Exact (observe schedule) broken := by
  refine ⟨fun values => values.any fun (a, b) => a != b, ?_⟩
  intro ⟨⟨o, d⟩, ⟨p, q⟩⟩
  cases o <;> cases d <;> cases p <;> cases q <;> rfl

private def unchanged : Edit := ((false, false), (false, false))
private def omitted : Edit := ((false, false), (true, false))
private def deferred : Edit := ((false, false), (false, true))

theorem needs_placement (qs : List Probe) (missing : .placement ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs unchanged = observe qs omitted := by
    apply List.map_congr_left
    intro q member
    cases q with
    | placement => exact False.elim (missing member)
    | owned | leaf | size => rfl
  cases exactness.same_label unchanged omitted same

theorem needs_deallocation (qs : List Probe) (noOwned : .owned ∉ qs) (noLeaf : .leaf ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs unchanged = observe qs deferred := by
    apply List.map_congr_left
    intro q member
    cases q with
    | owned => exact False.elim (noOwned member)
    | leaf => exact False.elim (noLeaf member)
    | placement | size => rfl
  cases exactness.same_label unchanged deferred same

theorem traces_minimum (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (needs_placement [] (by simp) exactness)
  | cons q rest =>
    cases rest with
    | nil =>
      cases q with
      | placement => exact False.elim (needs_deallocation [.placement] (by decide) (by decide) exactness)
      | owned => exact False.elim (needs_placement [.owned] (by decide) exactness)
      | leaf => exact False.elim (needs_placement [.leaf] (by decide) exactness)
      | size => exact False.elim (needs_placement [.size] (by decide) exactness)
    | cons _ _ => simp [schedule]

def policyName (p : Policy) : String :=
  (if p.1 then "omitted" else "cleanup") ++ "-" ++ (if p.2 then "deferred" else "immediate")

end AbiLean.SysvCxxDestructors
