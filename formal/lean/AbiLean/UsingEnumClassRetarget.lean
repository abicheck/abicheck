import AbiLean.UsingEnumRetarget

namespace AbiLean.UsingEnumClassRetarget

/-- Each access bit is false for public and true for protected. -/
structure Row where
  oldProtected : Bool
  newProtected : Bool
  binding : UsingEnumRetarget.Row

abbrev Key := Bool × Bool × UsingEnumRetarget.Key

def observed (row : Row) : Key :=
  (row.oldProtected, row.newProtected, row.binding.key)

def representative (row : Row) : Row :=
  ⟨row.oldProtected, row.newProtected, UsingEnumRetarget.representative row.binding⟩

theorem preserves (row : Row) : observed (representative row) = observed row := rfl

def canonical : List Row :=
  [false, true].flatMap fun oldProtected =>
    [false, true].flatMap fun newProtected =>
      UsingEnumRetarget.canonical.map fun binding => ⟨oldProtected, newProtected, binding⟩

def reference : List Row :=
  canonical.flatMap fun row =>
    [false, true].flatMap fun oldQualified =>
      [false, true].map fun newQualified =>
        { row with binding := ⟨row.binding.key, oldQualified, newQualified⟩ }

private theorem key_covered (key : Key) : key ∈ canonical.map observed := by
  obtain ⟨oldAccess, newAccess, name, oldOwner, newOwner⟩ := key
  cases oldAccess <;> cases newAccess <;> cases name <;> cases oldOwner <;>
    cases newOwner <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed :=
  key_covered (observed row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    32 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro pair member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 32 := by decide
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 32 := rfl
theorem reference_size : reference.length = 128 := rfl

end AbiLean.UsingEnumClassRetarget
