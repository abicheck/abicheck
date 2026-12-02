import AbiLean.PackIndexing

namespace AbiLean.AggregateDesignators

/-- Renamed member, reversed declaration order. -/
abbrev State := Bool × Bool

/-- Client: stable single name, changing single name, ordered list. -/
abbrev Row := State × State × Fin 3

def accepts (old new : State) (client : Fin 3) : Bool :=
  client == 0 || (old.1 == new.1 && (client == 1 || old.2 == new.2))

def observed (row : Row) : State × State × Bool × Bool :=
  (row.1, row.2.1, accepts row.1 row.1 row.2.2, accepts row.1 row.2.1 row.2.2)

def representative (row : Row) : Row :=
  (row.1, row.2.1, if accepts row.1 row.2.1 row.2.2 then 0
                  else if row.1.1 == row.2.1.1 then 2 else 1)

private theorem split_client (client : Fin 3) : client = 0 ∨ client = 1 ∨ client = 2 := by
  omega

theorem preserves (row : Row) : observed (representative row) = observed row := by
  obtain ⟨⟨oldName, oldOrder⟩, ⟨newName, newOrder⟩, client⟩ := row
  rcases split_client client with h | h | h <;> subst client <;>
    cases oldName <;> cases oldOrder <;> cases newName <;> cases newOrder <;> decide

def states : List State := [(false, false), (false, true), (true, false), (true, true)]

def reference : List Row :=
  states.flatMap fun old => states.flatMap fun new => (List.finRange 3).map fun client =>
    (old, new, client)

def canonical : List Row :=
  states.flatMap fun old => states.flatMap fun new =>
    if old == new then [(old, new, 0)]
    else if old.1 == new.1 then [(old, new, 0), (old, new, 2)]
    else [(old, new, 0), (old, new, 1)]

private theorem representative_mem (row : Row) : representative row ∈ canonical := by
  obtain ⟨⟨a, b⟩, ⟨c, d⟩, client⟩ := row
  rcases split_client client with h | h | h <;> subst client <;>
    cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  exact List.mem_map_of_mem observed (representative_mem row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    28 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 28 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 28 := rfl
theorem reference_size : reference.length = 48 := rfl

end AbiLean.AggregateDesignators
