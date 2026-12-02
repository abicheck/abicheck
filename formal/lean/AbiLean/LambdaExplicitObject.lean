import AbiLean.PackIndexing

namespace AbiLean.LambdaExplicitObject

/-- Member, static, and nonstatic with explicit object parameter. -/
abbrev Form := Fin 3
/-- Old and new forms, two source spellings, then the client. -/
abbrev Row := Form × Form × Bool × Bool × Fin 4

def accepts (form : Form) (client : Fin 4) : Bool :=
  client == 0 || client.val == form.val + 1

def observed (row : Row) : Form × Form × Bool × Bool :=
  let (old, new, _, _, client) := row
  (old, new, accepts old client, accepts new client)

def rejectedClient (form : Form) : Fin 4 :=
  if form == 0 then 2 else 1

def representative (row : Row) : Row :=
  let (old, new, _, _, client) := row
  (old, new, false, false,
    if old == new then (if accepts old client then 0 else rejectedClient old) else client)

def canonical : List Row :=
  (List.finRange 3).flatMap fun old => (List.finRange 3).flatMap fun new =>
    (if old == new then [0, rejectedClient old] else List.finRange 4).map
      fun client => (old, new, false, false, client)

def reference : List Row :=
  (List.finRange 3).flatMap fun old => (List.finRange 3).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 4).map fun client => (old, new, a, b, client)

private theorem split_form (form : Fin 3) : form = 0 ∨ form = 1 ∨ form = 2 := by omega
private theorem split_client (client : Fin 4) :
    client = 0 ∨ client = 1 ∨ client = 2 ∨ client = 3 := by omega

theorem preserves (row : Row) : observed (representative row) = observed row := by
  obtain ⟨old, new, a, b, client⟩ := row
  rcases split_form old with h | h | h <;> subst old <;>
    rcases split_form new with h | h | h <;> subst new <;>
    rcases split_client client with h | h | h | h <;> subst client <;>
    cases a <;> cases b <;> decide

private theorem representative_mem (row : Row) : representative row ∈ canonical := by
  obtain ⟨old, new, a, b, client⟩ := row
  rcases split_form old with h | h | h <;> subst old <;>
    rcases split_form new with h | h | h <;> subst new <;>
    rcases split_client client with h | h | h | h <;> subst client <;>
    cases a <;> cases b <;> decide

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  rw [← preserves row]
  exact List.mem_map_of_mem observed (representative_mem row)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    30 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 30 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 30 := rfl
set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 144 := rfl

end AbiLean.LambdaExplicitObject
