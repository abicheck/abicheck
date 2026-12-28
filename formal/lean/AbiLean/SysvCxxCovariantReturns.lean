import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxCovariantReturns

open AbiLean.HiddenContracts

/- The hierarchy is fixed within each edit. Receiver and result independently
   use a zero-offset non-virtual base, a secondary base, or a virtual base. -/
inductive Placement
  | primary | secondary | virtualBase
  deriving DecidableEq

abbrev Edit := Placement × Placement × Bool × Bool

def placements : List Placement := [.primary, .secondary, .virtualBase]

inductive Probe
  | qualified | qualifiedThis | receiverOffset | returnOffset
  | baseAddress | virtualThis | nullAddress | nullThis
  deriving DecidableEq

def bits : List Bool := [false, true]

def edits : List Edit :=
  placements.flatMap fun t => placements.flatMap fun r => bits.flatMap fun old =>
    bits.map fun new => (t, r, old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨t, r, old, new⟩
  cases t <;> cases r <;> cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide
theorem count : edits.length = 36 := by decide

def broken : Edit → Bool
  | (_, r, old, new) => r != .primary && old != new

def value : Probe → Edit → Nat
  | .qualified, e => if broken e then 0 else 1
  | .receiverOffset, (t, _, _, _) => if t = .primary then 0 else 16
  | .returnOffset, (_, r, _, _) => if r = .primary then 0 else 16
  | _, _ => 1

def observe (probes : List Probe) (e : Edit) : List Nat :=
  probes.map fun q => value q e

def schedule : List Probe := [.qualified]

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun xs => xs.any (· == 0), ?_⟩
  intro ⟨t, r, old, new⟩
  cases t <;> cases r <;> cases old <;> cases new <;> rfl

theorem needs_qualified (qs : List Probe) (missing : .qualified ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have same : observe qs (.virtualBase, .virtualBase, false, false) =
      observe qs (.virtualBase, .virtualBase, false, true) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | qualified => exact False.elim (missing member)
    | qualifiedThis | receiverOffset | returnOffset | baseAddress | virtualThis | nullAddress | nullThis => rfl
  cases exactness.same_label _ _ same

theorem minimum (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (needs_qualified [] (by simp) exactness)
  | cons _ _ => simp [schedule]

/- The audit compares L0 and L2 report fields. Unchanged signatures share a
   class. For changed signatures the key retains result offset and direction. -/
def key : Edit → Edit
  | (_, r, old, new) =>
    if old = new then (.primary, .primary, false, false)
    else (.primary, if r = .primary then .primary else .secondary, old, new)

def basis : List Edit := edits.filter fun e => key e == e

theorem key_mem (e : Edit) : key e ∈ basis := by
  rcases e with ⟨t, r, old, new⟩
  cases t <;> cases r <;> cases old <;> cases new <;> decide

theorem basis_size : basis.length = 5 := by decide
theorem keys_unique : (basis.map key).Nodup := by decide

theorem diagnostic_transfer {Obs : Type} (scan : Edit → Obs)
    (agrees : ∀ e, scan e = scan (key e)) (e : Edit) :
    scan e ∈ basis.map scan :=
  List.mem_map.mpr ⟨_, key_mem e, (agrees e).symm⟩

theorem minimum_comparisons {Obs : Type} (scan : Edit → Obs) (selected : List Edit)
    (separates : ∀ a b, scan a = scan b → key a = key b)
    (covers : ∀ e, scan e ∈ selected.map scan) : 5 ≤ selected.length := by
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨e, _, eq⟩ := List.mem_map.mp member
    obtain ⟨r, hr, agrees⟩ := List.mem_map.mp (covers e)
    exact List.mem_map.mpr ⟨r, hr, (separates r e agrees).trans eq⟩
  simpa only [List.length_map, basis_size] using
    PackIndexing.required_length _ _ keys_unique subset

def Placement.label : Placement → String
  | .primary => "primary"
  | .secondary => "secondary"
  | .virtualBase => "virtual"
def returned (b : Bool) : String := if b then "payload" else "token"

def label : Edit → String
  | (t, r, old, new) =>
    s!"{t.label}-receiver-{r.label}-result-{returned old}-to-{returned new}"

end AbiLean.SysvCxxCovariantReturns
