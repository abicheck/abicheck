import AbiLean.HiddenContracts
import AbiLean.PackIndexing

/- Two independent SysV AMD64 choices: a one- or two-word member-pointer
   parameter and the order of the two member-pointer fields in a 32-byte packet. -/
namespace AbiLean.SysvCxxMemberTransport

open AbiLean.HiddenContracts

abbrev Layout := Bool × Bool
abbrev Edit := Layout × Layout

inductive Probe
  | marker | field | pressure | methodWord
  deriving DecidableEq

def layouts : List Layout := [(false, false), (false, true), (true, false), (true, true)]

def edits : List Edit := layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨op, os⟩, ⟨np, ns⟩⟩
  cases op <;> cases os <;> cases np <;> cases ns <;> decide

theorem unique : edits.Nodup := by decide

def parameterChanged (e : Edit) : Bool := e.1.1 != e.2.1
def storageChanged (e : Edit) : Bool := e.1.2 != e.2.2

def broken (e : Edit) : Bool := e.1 != e.2

def value (probe : Probe) (e : Edit) : Nat :=
  match probe with
  | .marker => if parameterChanged e then (if e.1.1 then 16 else 197) else 173
  | .pressure => if parameterChanged e then (if e.1.1 then 1 else 24) else 173
  | .field => if storageChanged e then (if e.1.2 then 1 else 16) else 24
  | .methodWord => if storageChanged e then (if e.1.2 then 16 else 24) else 1

def observe (probes : List Probe) (e : Edit) : List (Nat × Nat) :=
  probes.map fun q => (value q (e.1, e.1), value q e)

def schedule : List Probe := [.marker, .field]

theorem exact : Exact (observe schedule) broken := by
  refine ⟨fun values => values.any fun (a, b) => a != b, ?_⟩
  intro ⟨⟨op, os⟩, ⟨np, ns⟩⟩
  cases op <;> cases os <;> cases np <;> cases ns <;> rfl

theorem header_facts_exact : Exact (fun e => (parameterChanged e, storageChanged e)) broken := by
  refine ⟨fun p => p.1 || p.2, ?_⟩
  intro ⟨⟨op, os⟩, ⟨np, ns⟩⟩
  cases op <;> cases os <;> cases np <;> cases ns <;> rfl

theorem counts :
    (edits.filter broken).length = 12 ∧
    (edits.filter (fun e => !broken e)).length = 4 := by decide

abbrev DiagnosticKey := Option Bool × Option Bool

def key (e : Edit) : DiagnosticKey :=
  (if parameterChanged e then some e.2.1 else none,
   if storageChanged e then some e.2.2 else none)

def canonical (e : Edit) : Edit :=
  let p := parameterChanged e
  let s := storageChanged e
  ((p && e.1.1, s && e.1.2), (p && e.2.1, s && e.2.2))

def basis : List Edit := edits.filter fun e => canonical e == e

theorem canonical_mem (e : Edit) : canonical e ∈ basis := by
  rcases e with ⟨⟨op, os⟩, ⟨np, ns⟩⟩
  cases op <;> cases os <;> cases np <;> cases ns <;> decide

theorem canonical_key (e : Edit) : key (canonical e) = key e := by
  rcases e with ⟨⟨op, os⟩, ⟨np, ns⟩⟩
  cases op <;> cases os <;> cases np <;> cases ns <;> rfl

theorem basis_size : basis.length = 9 := by decide

theorem keys_unique : (basis.map key).Nodup := by decide

/-- The native audit checks agreement on the structured diagnostics, including their text. -/
theorem diagnostic_transfer {Obs : Type} (scan : Edit → Obs)
    (agrees : ∀ e, scan e = scan (canonical e)) (e : Edit) :
    scan e ∈ basis.map scan :=
  List.mem_map.mpr ⟨_, canonical_mem e, (agrees e).symm⟩

theorem diagnostic_minimum {Obs : Type} (scan : Edit → Obs) (selected : List Edit)
    (separates : ∀ a b, scan a = scan b → key a = key b)
    (covers : ∀ e, scan e ∈ selected.map scan) :
    9 ≤ selected.length := by
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨e, _, eq⟩ := List.mem_map.mp member
    obtain ⟨r, hr, agrees⟩ := List.mem_map.mp (covers e)
    exact List.mem_map.mpr ⟨r, hr, (separates r e agrees).trans eq⟩
  simpa only [List.length_map, basis_size] using
    PackIndexing.required_length _ _ keys_unique subset

private def baseline : Edit := ((false, false), (false, false))
private def parameterOnly : Edit := ((false, false), (true, false))
private def storageOnly : Edit := ((false, false), (false, true))

private theorem needs_parameter (qs : List Probe) (marker : .marker ∉ qs)
    (pressure : .pressure ∉ qs) : ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs baseline = observe qs parameterOnly := by
    apply List.map_congr_left
    intro q member
    cases q with
    | marker => exact False.elim (marker member)
    | pressure => exact False.elim (pressure member)
    | field | methodWord => rfl
  cases exactness.same_label baseline parameterOnly same

private theorem needs_storage (qs : List Probe) (field : .field ∉ qs)
    (methodWord : .methodWord ∉ qs) : ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs baseline = observe qs storageOnly := by
    apply List.map_congr_left
    intro q member
    cases q with
    | field => exact False.elim (field member)
    | methodWord => exact False.elim (methodWord member)
    | marker | pressure => rfl
  cases exactness.same_label baseline storageOnly same

theorem minimum (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (needs_parameter [] (by simp) (by simp) exactness)
  | cons q rest =>
    cases rest with
    | nil =>
      cases q with
      | marker => exact False.elim (needs_storage [.marker] (by decide) (by decide) exactness)
      | pressure => exact False.elim (needs_storage [.pressure] (by decide) (by decide) exactness)
      | field => exact False.elim (needs_parameter [.field] (by decide) (by decide) exactness)
      | methodWord => exact False.elim (needs_parameter [.methodWord] (by decide) (by decide) exactness)
    | cons _ _ => simp [schedule]

def label (layout : Layout) : String :=
  (if layout.1 then "method" else "data") ++ "-arg-" ++
    (if layout.2 then "method" else "data") ++ "-first"

def caseName (e : Edit) : String := s!"{label e.1}-to-{label e.2}"

end AbiLean.SysvCxxMemberTransport
