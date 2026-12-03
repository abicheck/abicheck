import AbiLean.NoexceptOverrides

namespace AbiLean.CallbackNoexcept

open NoexceptOverrides (State specs states)

abbrev Row := State × State

def reference : List Row := states.flatMap fun old => states.map fun new => (old, new)

def canonical : List Row := specs.flatMap fun old => specs.map fun new => ((old, false), (new, false))

/-- Each pair contains both C and C++ linkage. The two exception-specification
values determine the fixed throwing client's acceptance and whether the
C++ linkage changes. The C-linkage name stays stable. -/
def observe (row : Row) : Bool × Bool × Bool × Bool × Bool :=
  (row.1.1, row.2.1, !row.1.1, !row.2.1, row.1.1 == row.2.1)

theorem reference_size : reference.length = 16 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨⟨old, _⟩, ⟨new, _⟩⟩ := row
  have selected : ((old, false), (new, false)) ∈ canonical := by
    apply List.mem_flatMap_of_mem (l := specs) (a := old) (by cases old <;> decide)
    exact List.mem_map_of_mem _ (by cases new <;> decide)
  exact List.mem_map.mpr ⟨_, selected, rfl⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 4 ≤ schedule.length := by
  have size : canonical.length = 4 := by decide
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.CallbackNoexcept
