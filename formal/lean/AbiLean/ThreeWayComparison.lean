import AbiLean.PackIndexing

namespace AbiLean.ThreeWayComparison

/-- Operators in release order, inline spelling in release order, then client. -/
abbrev Row := Bool × Bool × Bool × Bool × Fin 3

def accepts (available : Bool) (client : Fin 3) : Bool :=
  available || client == 0

def observed (row : Row) : Bool × Bool × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, accepts old client, accepts new client)

def representative (row : Row) : Row :=
  let (old, new, _, _, client) := row
  (old, new, false, false, if old && new || client == 0 then 0 else 1)

private theorem split_client (client : Fin 3) : client = 0 ∨ client = 1 ∨ client = 2 := by
  omega

theorem preserves (row : Row) : observed (representative row) = observed row := by
  obtain ⟨old, new, a, b, client⟩ := row
  rcases split_client client with h | h | h <;> subst client <;>
    cases old <;> cases new <;> cases a <;> cases b <;> decide

def canonical : List Row :=
  [false, true].flatMap fun old => [false, true].flatMap fun new =>
    if old && new then [(old, new, false, false, 0)]
    else [(old, new, false, false, 0), (old, new, false, false, 1)]

def reference : List Row :=
  [false, true].flatMap fun old => [false, true].flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 3).map fun client => (old, new, a, b, client)

private theorem representative_mem (row : Row) : representative row ∈ canonical := by
  obtain ⟨old, new, _, _, client⟩ := row
  change (old, new, false, false, if old && new || client == 0 then 0 else 1) ∈ canonical
  rcases split_client client with h | h | h <;> subst client <;>
    cases old <;> cases new <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  exact List.mem_map_of_mem observed (representative_mem row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    7 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 7 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 7 := rfl
theorem reference_size : reference.length = 48 := rfl

end AbiLean.ThreeWayComparison
