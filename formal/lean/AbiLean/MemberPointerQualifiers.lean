import AbiLean.PackIndexing

namespace AbiLean.MemberPointerQualifiers

/-- Unqualified, lvalue-qualified, and rvalue-qualified; then the evaluated
exception specification and its spelling choice. The owner and cv profile
are fixed. -/
abbrev State := Fin 3 × Bool × Bool
abbrev Row := State × State

def states (spellings : List Bool) : List State :=
  (List.finRange 3).flatMap fun ref =>
    [false, true].flatMap fun spec => spellings.map fun spelling => (ref, spec, spelling)

def pairs (ss : List State) : List Row := ss.flatMap fun old => ss.map fun new => (old, new)
def reference : List Row := pairs (states [false, true])
def canonical : List Row := pairs (states [false])

/-- Whether a mutable lvalue and rvalue can invoke the pointer, and whether
a throwing member pointer with the same ref-qualifier can be passed. -/
def clients (s : State) : Bool × Bool × Bool :=
  (s.1 != 2, s.1 != 1, !s.2.1)

/-- The C name is always stable. The Itanium C++ name is stable exactly
when the two type qualifiers have equal evaluated values. -/
def observe (row : Row) : (Bool × Bool × Bool) × (Bool × Bool × Bool) × Bool :=
  (clients row.1, clients row.2,
    row.1.1 == row.2.1 && row.1.2.1 == row.2.2.1)

private theorem mem_refs (i : Fin 3) : i ∈ List.finRange 3 := by
  have h : i.val < (List.finRange 3).length := by simp
  simpa using List.getElem_mem (l := List.finRange 3) (n := i.val) h

private theorem mem_state (r : Fin 3) (n : Bool) : (r, n, false) ∈ states [false] := by
  apply List.mem_flatMap_of_mem (mem_refs r)
  apply List.mem_flatMap_of_mem (a := n) (by cases n <;> decide)
  exact List.mem_map_of_mem _ (by simp)

set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 144 := by decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  obtain ⟨⟨r, n, _⟩, ⟨s, m, _⟩⟩ := row
  have chosen : ((r, n, false), (s, m, false)) ∈ canonical :=
    List.mem_flatMap_of_mem (mem_state r n) (List.mem_map_of_mem _ (mem_state s m))
  exact List.mem_map.mpr ⟨_, chosen, rfl⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 36 ≤ schedule.length := by
  have size : canonical.length = 36 := by decide
  have unique : (canonical.map observe).Nodup := by decide
  have subset : canonical.map observe ⊆ schedule.map observe := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [size] using PackIndexing.required_length (canonical.map observe) (schedule.map observe) unique subset

end AbiLean.MemberPointerQualifiers
