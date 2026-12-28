import AbiLean.HiddenContracts
import AbiLean.PackIndexing

/- The fixture distinguishes GCC 14's stack transport of this immovable
   derived record from the invisible reference emitted by Clang. -/
namespace AbiLean.SysvCxxDeletedMoves

open AbiLean.HiddenContracts

inductive Mode
  | copyMove | trivialMove | nontrivialMove | immovable
  deriving DecidableEq

inductive Argument
  | register | reference | stack
  deriving DecidableEq

inductive Probe
  | baseArgument | baseReturn | baseDestination | derivedArgument | derivedReturn | derivedDestination
  deriving DecidableEq

abbrev Edit := Mode × Mode

def modes : List Mode := [.copyMove, .trivialMove, .nontrivialMove, .immovable]
def edits : List Edit := modes.flatMap fun old => modes.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide

def indirect (mode : Mode) : Bool := mode == .nontrivialMove || mode == .immovable

def inheritedArgument (clang : Bool) (mode : Mode) : Argument :=
  if !indirect mode then .register
  else if !clang && mode == .immovable then .stack
  else .reference

def argumentObservation (old new : Argument) : Nat :=
  if old = new then 1 else
    match new with
    | .register => 0
    | .reference => 2
    | .stack => 3

def value (clang : Bool) (q : Probe) (e : Edit) : Nat :=
  let oldMemory := indirect e.1
  let newMemory := indirect e.2
  match q with
  | .baseArgument => if oldMemory == newMemory then 1 else if newMemory then 2 else 0
  | .baseReturn | .derivedReturn => if oldMemory == newMemory then 1 else 0
  | .baseDestination | .derivedDestination => if !oldMemory && newMemory then 61 else 23
  | .derivedArgument => argumentObservation
      (inheritedArgument false e.1) (inheritedArgument clang e.2)

def gccChanged (e : Edit) : Bool :=
  inheritedArgument false e.1 != inheritedArgument false e.2

def clangChanged (e : Edit) : Bool :=
  inheritedArgument true e.1 != inheritedArgument true e.2

theorem gcc_counts :
    (edits.filter gccChanged).length = 10 ∧ (edits.filter (fun e => !gccChanged e)).length = 6 := by
  decide

theorem clang_count : (edits.filter clangChanged).length = 8 := by decide

def schedule : List Probe := [.derivedArgument]

def observe (qs : List Probe) (e : Edit) : List Nat := qs.map fun q => value false q e

theorem detects : Exact (observe schedule) gccChanged := by
  refine ⟨fun values => values.any (· != 1), ?_⟩
  intro ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem minimum (qs : List Probe) (exactness : Exact (observe qs) gccChanged) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases exactness.same_label (.copyMove, .copyMove) (.copyMove, .immovable) rfl
  | cons _ _ => simp [schedule]

theorem clang_projection_insufficient : ¬ Exact clangChanged gccChanged := by
  intro exactness
  cases exactness.same_label (.nontrivialMove, .nontrivialMove) (.nontrivialMove, .immovable) rfl

theorem same_header_mixed_compilers :
    value false .derivedArgument (.immovable, .immovable) = 1 ∧
    value true .derivedArgument (.immovable, .immovable) = 2 := by decide

/- This diagnostic key is separate from the actual GCC transport. The
   full native comparison checks the equivalence of the reported findings. -/
def key (e : Edit) : Edit :=
  if e.1 = e.2 then (.copyMove, .copyMove)
  else if e.1 == .immovable && !indirect e.2 then (.nontrivialMove, e.2)
  else e

def basis : List Edit := edits.filter fun e => key e == e

theorem key_mem (e : Edit) : key e ∈ basis := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem basis_size : basis.length = 11 := by decide

theorem keys_unique : (basis.map key).Nodup := by decide

theorem diagnostic_transfer {Obs : Type} (scan : Edit → Obs)
    (agrees : ∀ e, scan e = scan (key e)) (e : Edit) :
    scan e ∈ basis.map scan :=
  List.mem_map.mpr ⟨_, key_mem e, (agrees e).symm⟩

theorem diagnostic_minimum {Obs : Type} (scan : Edit → Obs) (selected : List Edit)
    (separates : ∀ a b, scan a = scan b → key a = key b)
    (covers : ∀ e, scan e ∈ selected.map scan) :
    11 ≤ selected.length := by
  have subset : basis.map key ⊆ selected.map key := by
    intro k member
    obtain ⟨e, _, eq⟩ := List.mem_map.mp member
    obtain ⟨r, hr, agrees⟩ := List.mem_map.mp (covers e)
    exact List.mem_map.mpr ⟨r, hr, (separates r e agrees).trans eq⟩
  simpa only [List.length_map, basis_size] using
    PackIndexing.required_length _ _ keys_unique subset

def label : Mode → String
  | .copyMove => "copy-and-move"
  | .trivialMove => "trivial-move-only"
  | .nontrivialMove => "nontrivial-move-only"
  | .immovable => "immovable"

def caseName (e : Edit) : String := s!"{label e.1}-to-{label e.2}"

end AbiLean.SysvCxxDeletedMoves
