import AbiLean.PackIndexing

namespace AbiLean.ThreeCallableLevels

-- The type state records the outer, middle and leaf prototype bits.
-- The last bit in State records whether the leaf is written through an alias.
abbrev TypeState := Bool × Bool × Bool
abbrev State := TypeState × Bool
abbrev Row := State × State

def bits : List Bool := [false, true]

def typeStates : List TypeState :=
  bits.flatMap fun outer => bits.flatMap fun middle => bits.map (outer, middle, ·)

def pairs (states : List State) : List Row :=
  states.flatMap fun old => states.map (old, ·)

def reference : List Row := pairs (typeStates.flatMap fun shape => bits.map (shape, ·))

def representatives : List State := typeStates.map (·, true)

def canonical : List Row := pairs representatives

def observe (row : Row) : TypeState × TypeState := (row.1.1, row.2.1)

set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 256 := by decide
theorem canonical_size : canonical.length = 64 := by decide

theorem represented (shape : TypeState) : (shape, true) ∈ representatives := by
  rcases shape with ⟨outer, middle, leaf⟩
  cases outer <;> cases middle <;> cases leaf <;> decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  apply List.mem_map.mpr
  refine ⟨((row.1.1, true), (row.2.1, true)), ?_, rfl⟩
  exact List.mem_flatMap.mpr ⟨_, represented _, List.mem_map.mpr ⟨_, represented _, rfl⟩⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 64 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.ThreeCallableLevels
