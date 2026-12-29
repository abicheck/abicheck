import AbiLean.HiddenContracts
import AbiLean.PackIndexing

/- A copy constructor on the input and a destructor on the result control
   two independent invisible-reference decisions in the Itanium ABI. -/
namespace AbiLean.SysvCxxSpecialCalls

open AbiLean.HiddenContracts

abbrev Layout := Bool × Bool
abbrev Edit := Layout × Layout

inductive Probe
  | argument | returned | box
  deriving DecidableEq

def layouts : List Layout := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨oc, od⟩, ⟨nc, nd⟩⟩
  cases oc <;> cases od <;> cases nc <;> cases nd <;> decide

theorem unique : edits.Nodup := by decide

def copyChanged (e : Edit) : Bool := e.1.1 != e.2.1
def destructorChanged (e : Edit) : Bool := e.1.2 != e.2.2
def broken (e : Edit) : Bool := e.1 != e.2

def value (q : Probe) (e : Edit) : Nat :=
  match q with
  | .argument => if copyChanged e then (if e.1.1 then 0 else 2) else 1
  | .returned => if destructorChanged e then 0 else 1
  | .box => if !e.1.2 && e.2.2 then 61 else 23

def schedule : List Probe := [.argument, .returned]

def observe (qs : List Probe) (e : Edit) : List (Nat × Nat) :=
  qs.map fun q => (value q (e.1, e.1), value q e)

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun values => values.any fun (a, b) => a != b, ?_⟩
  intro ⟨⟨oc, od⟩, ⟨nc, nd⟩⟩
  cases oc <;> cases od <;> cases nc <;> cases nd <;> rfl

private def baseline : Edit := ((false, false), (false, false))
private def argumentOnly : Edit := ((false, false), (true, false))
private def resultOnly : Edit := ((false, false), (false, true))

theorem needs_argument (qs : List Probe) (missing : .argument ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs baseline = observe qs argumentOnly := by
    apply List.map_congr_left
    intro q member
    cases q with
    | argument => exact False.elim (missing member)
    | returned | box => rfl
  cases exactness.same_label baseline argumentOnly same

theorem needs_result (qs : List Probe) (missing : .returned ∉ qs) (noBox : .box ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs baseline = observe qs resultOnly := by
    apply List.map_congr_left
    intro q member
    cases q with
    | returned => exact False.elim (missing member)
    | box => exact False.elim (noBox member)
    | argument => rfl
  cases exactness.same_label baseline resultOnly same

theorem minimum (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (needs_argument [] (by simp) exactness)
  | cons q rest =>
    cases rest with
    | nil =>
      cases q with
      | returned => exact False.elim (needs_argument [.returned] (by decide) exactness)
      | box => exact False.elim (needs_argument [.box] (by decide) exactness)
      | argument => exact False.elim (needs_result [.argument] (by decide) (by decide) exactness)
    | cons _ _ => simp [schedule]

abbrev DiagnosticKey := Option Bool × Option Bool

def key (e : Edit) : DiagnosticKey :=
  (if copyChanged e then some e.2.1 else none,
   if destructorChanged e then some e.2.2 else none)

def canonical (e : Edit) : Edit :=
  let c := copyChanged e
  let d := destructorChanged e
  ((c && e.1.1, d && e.1.2), (c && e.2.1, d && e.2.2))

def basis : List Edit := edits.filter fun e => canonical e == e

theorem canonical_mem (e : Edit) : canonical e ∈ basis := by
  rcases e with ⟨⟨oc, od⟩, ⟨nc, nd⟩⟩
  cases oc <;> cases od <;> cases nc <;> cases nd <;> decide

theorem canonical_key (e : Edit) : key (canonical e) = key e := by
  rcases e with ⟨⟨oc, od⟩, ⟨nc, nd⟩⟩
  cases oc <;> cases od <;> cases nc <;> cases nd <;> rfl

theorem basis_size : basis.length = 9 := by decide
theorem keys_unique : (basis.map key).Nodup := by decide

/-- Native checks discharge agreement for the measured diagnostic projection. -/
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

def label (layout : Layout) : String :=
  (if layout.1 then "copy" else "trivial-copy") ++ "-" ++
    (if layout.2 then "destructor" else "trivial-destructor")

def caseName (e : Edit) : String := s!"{label e.1}-to-{label e.2}"

end AbiLean.SysvCxxSpecialCalls
