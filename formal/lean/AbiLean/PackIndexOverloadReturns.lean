import AbiLean.PackIndexArrayReturns

namespace AbiLean.PackIndexOverloadReturns

open PackIndexArrayReturns (Scenario Key compact canonical keys_complete)

inductive Overload where
  | first
  | second
  deriving DecidableEq

/-- The coordinates identify two stable overload symbols. Each fixture
    checks these symbols independently with a compiled caller. -/
def findings (row : Scenario) : List Overload :=
  let (firstChanged, secondChanged) := PackIndexArrayReturns.edits row
  (if firstChanged then [.first] else []) ++ (if secondChanged then [.second] else [])

def observation (row : Scenario) : Key × List Overload :=
  (PackIndexArrayReturns.observed row, findings row)

theorem compact_preserves (row : Scenario) :
    ∃ retained ∈ compact, observation retained = observation row := by
  exact ⟨canonical (observation row).1,
    List.mem_map_of_mem canonical (keys_complete (observation row).1), rfl⟩

theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ key : Key, key ∈ schedule.map (fun row => (observation row).1)) :
    16 ≤ schedule.length :=
  PackIndexArrayReturns.minimum_rows schedule covered

theorem swapped_returns_both_reported (left right : Bool) (distinct : left ≠ right)
    (oldSpelling newSpelling : Bool) :
    findings (((left, right), oldSpelling), ((right, left), newSpelling)) =
      [.first, .second] := by
  cases left <;> cases right <;> simp_all [findings, PackIndexArrayReturns.edits,
    PackIndexArrayReturns.observed]

end AbiLean.PackIndexOverloadReturns
