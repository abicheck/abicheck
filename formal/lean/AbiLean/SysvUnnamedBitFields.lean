import AbiLean.PackIndexing

/- Compiler observations for a single float at byte zero followed by an
   unnamed unsigned-long bit-field. The finite domain names the exact widths
   checked independently by native replay. -/
namespace AbiLean.SysvUnnamedBitFields

inductive Width | zero | eight | thirtyTwo
  deriving DecidableEq

def widths : List Width := [.zero, .eight, .thirtyTwo]

theorem widths_cover (width : Width) : width ∈ widths := by cases width <;> decide

def widthBits : Width → Nat
  | .zero => 0 | .eight => 8 | .thirtyTwo => 32

def size : Width → Nat
  | .zero | .eight | .thirtyTwo => 8

inductive Compiler | gcc | clang
  deriving DecidableEq

inductive Carrier | integer | sse
  deriving DecidableEq

def carrier : Compiler → Width → Carrier
  | .gcc, .eight | .gcc, .thirtyTwo => .integer
  | _, _ => .sse

/-- The inputs available at L2 agree for a fixed width and identical headers. -/
def declaredObservation (width : Width) (_ : Compiler) := (size width, 4, 0, widthBits width)

theorem same_declared_layout_different_transport :
    declaredObservation .eight .gcc = declaredObservation .eight .clang ∧
    carrier .gcc .eight ≠ carrier .clang .eight := by decide

def signature (width : Width) := (carrier .gcc width, carrier .clang width)
def basis : List Width := [.zero, .eight]

theorem basis_covers (width : Width) : signature width ∈ basis.map signature := by
  cases width <;> decide

theorem basis_minimum (schedule : List Width)
    (covers : ∀ width, signature width ∈ schedule.map signature) : 2 ≤ schedule.length := by
  have unique : (basis.map signature).Nodup := by decide
  have subset : basis.map signature ⊆ schedule.map signature := by
    intro k member
    obtain ⟨width, _, rfl⟩ := List.mem_map.mp member
    exact covers width
  simpa [basis] using PackIndexing.required_length _ _ unique subset

def breaks (width : Width) (old new : Compiler) : Bool :=
  decide (carrier old width ≠ carrier new width)

theorem outcome_preserved (a b : Width) (same : signature a = signature b) (old new : Compiler) :
    breaks a old new = breaks b old new := by
  have gcc := congrArg Prod.fst same
  have clang := congrArg Prod.snd same
  cases old <;> cases new <;> simp [breaks, signature] at *
  · rw [gcc, clang]
  · rw [gcc, clang]

def entryDiagnostic (width : Width) (old new : Compiler) (oldDwarf newDwarf : Bool) : Bool :=
  oldDwarf && newDwarf && breaks width old new

theorem entry_diagnostic_exact (width : Width) (old new : Compiler) :
    entryDiagnostic width old new true true = breaks width old new := by rfl

theorem entry_diagnostic_needs_both (oldDwarf newDwarf : Bool) :
    entryDiagnostic .eight .gcc .clang oldDwarf newDwarf = true ↔
      oldDwarf = true ∧ newDwarf = true := by
  cases oldDwarf <;> cases newDwarf <;> decide

def label : Carrier → String
  | .integer => "i" | .sse => "s"

def csvRow (width : Width) : String :=
  ",".intercalate [toString (widthBits width), toString (size width), "4",
    label (carrier .gcc width), label (carrier .clang width)]

end AbiLean.SysvUnnamedBitFields
