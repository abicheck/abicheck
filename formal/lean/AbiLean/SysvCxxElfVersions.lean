import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxElfVersions

open AbiLean.HiddenContracts

inductive Version
  | v1 | v2
  deriving DecidableEq

inductive Provider
  | dual1 | dual2 | retained1 | removed1 | retained2 | removed2
  deriving DecidableEq

inductive Probe
  | link1 | link2 | lookup
  deriving DecidableEq

inductive Outcome
  | value (n : Nat) | missingNode | missingBinding
  deriving DecidableEq

abbrev Edit := Version × Provider

def dual : Version → Provider
  | .v1 => .dual1
  | .v2 => .dual2

def defaultVersion : Provider → Version
  | .dual2 | .retained2 | .removed2 => .v2
  | _ => .v1

def providers : List Provider := [.dual1, .dual2, .retained1, .removed1, .retained2, .removed2]
def edits : List Edit := [Version.v1, .v2].flatMap fun old => providers.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide

def versionValue : Version → Nat
  | .v1 => 22
  | .v2 => 34

def bind : Provider → Version → Outcome
  | .retained1, .v2 | .retained2, .v1 => .missingBinding
  | .removed1, .v2 | .removed2, .v1 => .missingNode
  | _, v => .value (versionValue v)

def native (p : Provider) : Probe → Outcome
  | .link1 => bind p .v1
  | .link2 => bind p .v2
  | .lookup => .value (versionValue (defaultVersion p))

def observe (qs : List Probe) (e : Edit) : List (Outcome × Outcome) :=
  qs.map fun q => (native (dual e.1) q, native e.2 q)

def schedule : List Probe := [.link1, .link2, .lookup]

/-- Both released linked consumers and the released default lookup are in scope. -/
def drift (e : Edit) : Bool := dual e.1 != e.2

theorem detects : Exact (observe schedule) drift := by
  refine ⟨fun values => values.any fun (a, b) => a != b, ?_⟩
  intro ⟨old, new⟩
  cases old <;> cases new <;> rfl

private def witness : Probe → Edit × Edit
  | .link1 => ((.v2, .dual2), (.v2, .retained2))
  | .link2 => ((.v1, .dual1), (.v1, .retained1))
  | .lookup => ((.v1, .dual1), (.v1, .dual2))

theorem needs_each (qs : List Probe) (p : Probe) (missing : p ∉ qs) :
    ¬ Exact (observe qs) drift := by
  intro exactness
  have same : observe qs (witness p).1 = observe qs (witness p).2 := by
    apply List.map_congr_left
    intro q member
    have different : p ≠ q := fun eq => missing (eq ▸ member)
    cases p <;> cases q <;> first | rfl | exact False.elim (different rfl)
  have labels := exactness.same_label _ _ same
  cases p <;> cases labels

theorem minimum (qs : List Probe) (exactness : Exact (observe qs) drift) :
    schedule.length ≤ qs.length := by
  have subset : schedule ⊆ qs := by
    intro p _
    by_cases member : p ∈ qs
    · exact member
    · exact False.elim (needs_each qs p member exactness)
  exact PackIndexing.required_length _ _ (by decide) subset

def key (e : Edit) : Edit :=
  if dual e.1 = e.2 then (.v1, .dual1)
  else if e.2 == .dual1 || e.2 == .dual2 then e
  else (.v1, e.2)

def basis : List Edit := edits.filter fun e => key e == e

theorem key_mem (e : Edit) : key e ∈ basis := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem basis_size : basis.length = 7 := by decide
theorem keys_unique : (basis.map key).Nodup := by decide

theorem diagnostic_transfer {Obs : Type} (scan : Edit → Obs)
    (agrees : ∀ e, scan e = scan (key e)) (e : Edit) :
    scan e ∈ basis.map scan :=
  List.mem_map.mpr ⟨_, key_mem e, (agrees e).symm⟩

theorem diagnostic_minimum {Obs : Type} (scan : Edit → Obs) (selected : List Edit)
    (separates : ∀ a b, scan a = scan b → key a = key b)
    (covers : ∀ e, scan e ∈ selected.map scan) : 7 ≤ selected.length := by
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨e, _, eq⟩ := List.mem_map.mp member
    obtain ⟨r, hr, agreement⟩ := List.mem_map.mp (covers e)
    exact List.mem_map.mpr ⟨r, hr, (separates r e agreement).trans eq⟩
  simpa only [List.length_map, basis_size] using
    PackIndexing.required_length _ _ keys_unique subset

def label : Provider → String
  | .dual1 => "dual-default-1"
  | .dual2 => "dual-default-2"
  | .retained1 => "only-1-retained-node"
  | .removed1 => "only-1-removed-node"
  | .retained2 => "only-2-retained-node"
  | .removed2 => "only-2-removed-node"

def caseName (e : Edit) : String := s!"{label (dual e.1)}-to-{label e.2}"

def encode : Outcome → String
  | .value n => s!"value,{n}"
  | .missingNode => "missing-node,1"
  | .missingBinding => "missing-binding,127"

end AbiLean.SysvCxxElfVersions
