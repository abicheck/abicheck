import AbiLean.PackIndexing

namespace AbiLean.NoexceptOverrides

/-- Profiles 0, 1 and 2 designate an open virtual method, a final method and
a method of a final class. Each profile stays fixed across the comparison.
A state stores the evaluated exception specification and its spelling. -/
abbrev State := Bool × Bool
abbrev Row := Fin 3 × State × State

def specs : List Bool := [false, true]
def states : List State := specs.flatMap fun spec => specs.map fun spelling => (spec, spelling)

def reference : List Row := (List.finRange 3).flatMap fun profile =>
  states.flatMap fun old => states.map fun new => (profile, old, new)

def canonical : List Row := (List.finRange 3).flatMap fun profile =>
  specs.flatMap fun old => specs.map fun new => (profile, (old, false), (new, false))

def accepts (profile : Fin 3) (spec : Bool) : Bool := (profile == 0) && !spec

/-- Preserve each proof of finality as a distinct profile so the fixture
still exercises both sources of evidence. The fixed throwing override and
the two evaluated specifications are the only client observations. -/
def observe (row : Row) : Fin 3 × Bool × Bool × Bool × Bool :=
  (row.1, row.2.1.1, row.2.2.1, accepts row.1 row.2.1.1, accepts row.1 row.2.2.1)

theorem reference_size : reference.length = 48 := by decide

theorem canonical_size : canonical.length = 12 := by decide

private theorem mem_finRange (mode : Fin 3) : mode ∈ List.finRange 3 := by
  have h : mode.val < (List.finRange 3).length := by simp
  simpa using List.getElem_mem (l := List.finRange 3) (n := mode.val) h

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨mode, ⟨before, _⟩, ⟨after, _⟩⟩ := row
  have selected : (mode, (before, false), (after, false)) ∈ canonical := by
    apply List.mem_flatMap_of_mem (mem_finRange mode)
    apply List.mem_flatMap_of_mem (l := specs) (a := before) (by cases before <;> decide)
    exact List.mem_map_of_mem _ (by cases after <;> decide)
  exact List.mem_map.mpr ⟨_, selected, rfl⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 12 ≤ schedule.length := by
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [canonical_size] using PackIndexing.required_length
    (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.NoexceptOverrides
