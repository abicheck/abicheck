import AbiLean.PackIndexArrayReturns

namespace AbiLean.PackIndexMethodReplacements

open PackIndexArrayReturns (Scenario Key compact canonical keys_complete)

/-- The coordinates identify the selected return and the method's ELF symbol.
    The compiler checks the distinct symbols and exact return types. -/
def oldImportResolves (row : Scenario) : Bool := !(PackIndexArrayReturns.edits row).2

def reportsReturnChange (row : Scenario) : Bool :=
  oldImportResolves row && (PackIndexArrayReturns.edits row).1

def observation (row : Scenario) : Key × Bool × Bool :=
  (PackIndexArrayReturns.observed row, oldImportResolves row, reportsReturnChange row)

theorem compact_preserves (row : Scenario) :
    ∃ retained ∈ compact, observation retained = observation row := by
  exact ⟨canonical (observation row).1,
    List.mem_map_of_mem canonical (keys_complete (observation row).1), rfl⟩

theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ key : Key, key ∈ schedule.map (fun row => (observation row).1)) :
    16 ≤ schedule.length :=
  PackIndexArrayReturns.minimum_rows schedule covered

/-- A simultaneous return and qualifier edit still removes the old lookup key.
    The stable-symbol return detector has no common symbol to compare. -/
theorem replacement_blocks_stable_return_comparison (row : Scenario)
    (changedSymbol : (PackIndexArrayReturns.edits row).2 = true) :
    oldImportResolves row = false ∧ reportsReturnChange row = false := by
  simp [oldImportResolves, reportsReturnChange, changedSymbol]

end AbiLean.PackIndexMethodReplacements
