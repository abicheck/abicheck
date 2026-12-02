import AbiLean.LambdaStatic

namespace AbiLean.LambdaDeducedObject

/-- Concrete or deduced receiver in release order, two spellings, then client. -/
abbrev Row := Bool × Bool × Bool × Bool × Fin 4

/-- On this fixture, both template specialization clients accept the same releases. -/
def project (row : Row) : LambdaStatic.Row :=
  let (old, new, a, b, client) := row
  (old, new, a, b, if client == 0 then 0 else if client == 1 then 1 else 2)

def lift (row : LambdaStatic.Row) : Row :=
  let (old, new, a, b, client) := row
  (old, new, a, b, ⟨client.val, by omega⟩)

private theorem project_lift (row : LambdaStatic.Row) : project (lift row) = row := by
  obtain ⟨old, new, a, b, client⟩ := row
  have split : client = 0 ∨ client = 1 ∨ client = 2 := by omega
  rcases split with h | h | h <;> subst client <;> rfl

def observed (row : Row) : Bool × Bool × Bool × Bool :=
  LambdaStatic.observed (project row)

def canonical : List Row := LambdaStatic.canonical.map lift

def reference : List Row :=
  [false, true].flatMap fun old => [false, true].flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 4).map fun client => (old, new, a, b, client)

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  have coverage := LambdaStatic.canonical_covers (project row)
  obtain ⟨source, selected, same⟩ := List.mem_map.mp coverage
  apply List.mem_map.mpr
  refine ⟨lift source, List.mem_map_of_mem lift selected, ?_⟩
  simpa [observed, project_lift] using same

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    10 ≤ schedule.length := by
  have reduced : ∀ row : LambdaStatic.Row,
      LambdaStatic.observed row ∈ (schedule.map project).map LambdaStatic.observed := by
    intro row
    have included := covered (lift row)
    simpa [observed, project_lift, List.map_map, Function.comp_def] using included
  simpa using LambdaStatic.minimum_rows (schedule.map project) reduced

theorem canonical_size : canonical.length = 10 := rfl
theorem reference_size : reference.length = 64 := rfl

end AbiLean.LambdaDeducedObject
