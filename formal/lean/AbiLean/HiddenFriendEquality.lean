import AbiLean.PackIndexing

namespace AbiLean.HiddenFriendEquality

inductive State where
  | callable | deleted | absent
  deriving DecidableEq

inductive Outcome where
  | accepted | deleted | absent | qualifiedUnavailable
  deriving DecidableEq

/-- Old and new declaration state, their access sections, and the client. -/
abbrev Row := State × State × Bool × Bool × Fin 4

def states : List State := [.callable, .deleted, .absent]

def result (state : State) (client : Fin 4) : Outcome :=
  if client == 0 then .accepted
  else if client == 3 then .qualifiedUnavailable
  else match state with
    | .callable => .accepted
    | .deleted => .deleted
    | .absent => .absent

def observed (row : Row) : State × State × Outcome × Outcome :=
  let (old, new, _, _, client) := row
  (old, new, result old client, result new client)

def representative (row : Row) : Row :=
  let (old, new, _, _, client) := row
  let keep := if client == 3 then 3
    else if client == 0 || (old == .callable && new == .callable) then 0 else 1
  (old, new, false, false, keep)

def canonical : List Row :=
  states.flatMap fun old => states.flatMap fun new =>
    if old == .callable && new == .callable
    then [(old, new, false, false, 0), (old, new, false, false, 3)]
    else [(old, new, false, false, 0), (old, new, false, false, 3),
          (old, new, false, false, 1)]

def reference : List Row :=
  states.flatMap fun old => states.flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 4).map fun client => (old, new, a, b, client)

private theorem split_client (client : Fin 4) :
    client = 0 ∨ client = 1 ∨ client = 2 ∨ client = 3 := by
  omega

theorem preserves (row : Row) : observed (representative row) = observed row := by
  obtain ⟨old, new, a, b, client⟩ := row
  rcases split_client client with h | h | h | h <;> subst client <;>
    cases old <;> cases new <;> cases a <;> cases b <;> decide

private theorem representative_mem (row : Row) : representative row ∈ canonical := by
  obtain ⟨old, new, a, b, client⟩ := row
  rcases split_client client with h | h | h | h <;> subst client <;>
    cases old <;> cases new <;> cases a <;> cases b <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  exact List.mem_map_of_mem observed (representative_mem row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    26 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 26 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 26 := rfl
set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 144 := rfl

end AbiLean.HiddenFriendEquality
