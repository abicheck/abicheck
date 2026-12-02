import AbiLean.PackIndexing

namespace AbiLean.LineMarkers

abbrev Location := Bool × Bool
abbrev Row := Location × Location × Bool × Bool

def reported (location : Location) : Nat × String :=
  (if location.1 then 200 else 100,
   if location.2 then "published-b.hpp" else "published-a.hpp")

def observed (row : Row) : (Nat × String) × (Nat × String) :=
  (reported row.1, reported row.2.1)

/-- Keep the GNU spelling for both releases. -/
def representative (row : Row) : Row := (row.1, row.2.1, false, false)

theorem preserves (row : Row) : observed (representative row) = observed row := rfl

def locations : List Location :=
  [(false, false), (false, true), (true, false), (true, true)]

def canonical : List Row :=
  locations.flatMap fun old => locations.map fun new => (old, new, false, false)

def reference : List Row :=
  canonical.flatMap fun row =>
    [false, true].flatMap fun oldStandard =>
      [false, true].map fun newStandard => (row.1, row.2.1, oldStandard, newStandard)

private theorem representative_present (row : Row) : representative row ∈ canonical := by
  obtain ⟨⟨oldLine, oldFile⟩, ⟨newLine, newFile⟩, _, _⟩ := row
  change ((oldLine, oldFile), (newLine, newFile), false, false) ∈ canonical
  cases oldLine <;> cases oldFile <;> cases newLine <;> cases newFile <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  exact List.mem_map_of_mem observed (representative_present row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    16 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro pair member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 16 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 16 := rfl
theorem reference_size : reference.length = 64 := rfl

end AbiLean.LineMarkers
