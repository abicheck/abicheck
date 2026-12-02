import AbiLean.PackIndexing

namespace AbiLean.LambdaValueCV

/-- Top-level cv bits, then the two declaration spellings. -/
abbrev Row := Fin 4 × Fin 4 × Bool × Bool

/-- The compiler oracle fixes the rest of the signature and checks the same
pointer types on every header for the named specializations. -/
def pointerObserved (_ : Row) : Unit := ()

def bodyObserved (row : Row) : Fin 4 × Fin 4 :=
  (row.1, row.2.1)

def pointerSchedule : List Row := [(0, 0, false, false)]

def bodySchedule : List Row :=
  (List.finRange 4).flatMap fun old =>
    (List.finRange 4).map fun new => (old, new, false, false)

def reference : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    [false, true].flatMap fun before => [false, true].map fun after =>
      (old, new, before, after)

private theorem mem_finRange (i : Fin n) : i ∈ List.finRange n := by
  have h : i.val < (List.finRange n).length := by simp
  simpa using List.getElem_mem (l := List.finRange n) (n := i.val) h

theorem reference_contains (row : Row) : row ∈ reference := by
  obtain ⟨old, new, before, after⟩ := row
  apply List.mem_flatMap_of_mem (mem_finRange old)
  apply List.mem_flatMap_of_mem (mem_finRange new)
  apply List.mem_flatMap_of_mem (l := [false, true]) (a := before) (by cases before <;> simp)
  exact List.mem_map_of_mem _ (by cases after <;> simp)

theorem pointer_coverage (row : Row) :
    pointerObserved row ∈ pointerSchedule.map pointerObserved := by
  simp [pointerObserved, pointerSchedule]

theorem body_coverage (row : Row) :
    bodyObserved row ∈ bodySchedule.map bodyObserved := by
  obtain ⟨old, new, _, _⟩ := row
  have present : (old, new, false, false) ∈ bodySchedule :=
    List.mem_flatMap_of_mem (mem_finRange old) (List.mem_map_of_mem _ (mem_finRange new))
  exact List.mem_map.mpr ⟨_, present, rfl⟩

theorem pointer_size : pointerSchedule.length = 1 := rfl
theorem body_size : bodySchedule.length = 16 := rfl
theorem reference_size : reference.length = 64 := rfl

theorem minimum_pointer_rows (schedule : List Row)
    (covered : ∀ row : Row, pointerObserved row ∈ schedule.map pointerObserved) :
    1 ≤ schedule.length := by
  cases schedule with
  | nil =>
    have impossible := covered (0, 0, false, false)
    simp at impossible
  | cons => simp

theorem minimum_body_rows (schedule : List Row)
    (covered : ∀ row : Row, bodyObserved row ∈ schedule.map bodyObserved) :
    16 ≤ schedule.length := by
  have unique : (bodySchedule.map bodyObserved).Nodup := by decide
  have subset : bodySchedule.map bodyObserved ⊆ schedule.map bodyObserved := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  simpa [body_size] using PackIndexing.required_length
    (bodySchedule.map bodyObserved) (schedule.map bodyObserved) unique subset

end AbiLean.LambdaValueCV
