import AbiLean.NamedUnicode

namespace AbiLean.FloatingUserLiteral

abbrev Meaning := NamedUnicode.Meaning
abbrev State := Meaning × Fin 2
abbrev Row := State × State × Meaning
abbrev Observation := NamedUnicode.Observation

def value (meaning : Meaning) : Nat :=
  meaning.val + 2 + meaning.val / 3

theorem result_values : ((List.finRange 4).map value) = [2, 3, 4, 6] := rfl

def embed (row : Row) : NamedUnicode.Row :=
  let (old, new, client) := row
  ((old.1, 0, 0), (new.1, 0, 0), client)

def project (row : NamedUnicode.Row) : Row :=
  let (old, new, client) := row
  ((old.1, 0), (new.1, 0), client)

def observe (row : Row) : Observation :=
  NamedUnicode.observe (embed row)

theorem observe_project (row : NamedUnicode.Row) :
    observe (project row) = NamedUnicode.observe row := by
  rcases row with ⟨⟨_, _, _⟩, ⟨_, _, _⟩, _⟩
  rfl

def states : List State := (List.finRange 4).flatMap fun result =>
  (List.finRange 2).map fun spelling => (result, spelling)

def reference : List Row := states.flatMap fun old =>
  states.flatMap fun new => (List.finRange 4).map fun client => (old, new, client)

def canonical : List Row := NamedUnicode.canonical.map project

set_option maxRecDepth 8192 in
theorem reference_size : reference.length = 256 := rfl

theorem canonical_size : canonical.length = 44 := by
  simp [canonical, NamedUnicode.canonical_size]

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨w, member, same⟩ := List.mem_map.mp (NamedUnicode.canonical_covers (embed row))
  exact List.mem_map.mpr ⟨project w, List.mem_map.mpr ⟨w, member, rfl⟩,
    (observe_project w).trans same⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 44 ≤ schedule.length := by
  have lower := NamedUnicode.minimum_rows (schedule.map embed) (by
    intro row
    rw [← observe_project row]
    simpa [List.map_map, Function.comp_def, observe] using covered (project row))
  simpa using lower

/-- The minimum with the two semantic release results fixed. -/
theorem minimum_clients_for_pair (old new : Meaning) (schedule : List Meaning)
    (covered : ∀ client, NamedUnicode.outcome old new client ∈
      schedule.map (NamedUnicode.outcome old new)) :
    (if old == new then 2 else 3) ≤ schedule.length :=
  NamedUnicode.minimum_clients_for_pair old new schedule covered

end AbiLean.FloatingUserLiteral
