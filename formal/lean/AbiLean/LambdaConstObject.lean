import AbiLean.LambdaExplicitObject

namespace AbiLean.LambdaConstObject

/-- Concrete, forwarding, and const lvalue explicit object parameters. -/
abbrev Form := Fin 3
/-- Old and new forms, two source spellings, then one of six frozen clients. -/
abbrev Row := Form × Form × Bool × Bool × Fin 6

/-- A shared lvalue client matches a dedicated client when only one release
is a template. It matches the stable client when both releases are templates. -/
def sharedClient (old new : Form) : Fin 4 :=
  if old == 0 then
    if new == 0 then 2 else ⟨new.val + 1, Nat.succ_lt_succ new.isLt⟩
  else if new == 0 then ⟨old.val + 1, Nat.succ_lt_succ old.isLt⟩ else 0

def project (row : Row) : LambdaExplicitObject.Row :=
  let (old, new, a, b, client) := row
  (old, new, a, b, if h : client.val < 4 then ⟨client.val, h⟩ else sharedClient old new)

def lift (row : LambdaExplicitObject.Row) : Row :=
  let (old, new, a, b, client) := row
  (old, new, a, b, ⟨client.val, by omega⟩)

private theorem project_lift (row : LambdaExplicitObject.Row) : project (lift row) = row := by
  obtain ⟨old, new, a, b, client⟩ := row
  simp [project, lift, client.isLt]

def accepts (form : Form) (client : Fin 6) : Bool :=
  if client.val < 4 then client == 0 || client.val == form.val + 1 else !(form == 0)

def observed (row : Row) : Form × Form × Bool × Bool :=
  LambdaExplicitObject.observed (project row)

private theorem split_form (form : Fin 3) : form = 0 ∨ form = 1 ∨ form = 2 := by omega

theorem observation_agrees (row : Row) :
    observed row = (let (old, new, _, _, client) := row
                    (old, new, accepts old client, accepts new client)) := by
  obtain ⟨old, new, a, b, client⟩ := row
  have clientCases : client = 0 ∨ client = 1 ∨ client = 2 ∨ client = 3 ∨ client = 4 ∨
      client = 5 := by omega
  rcases split_form old with h | h | h <;> subst old <;>
    rcases split_form new with h | h | h <;> subst new <;>
    rcases clientCases with h | h | h | h | h | h <;> subst client <;>
    cases a <;> cases b <;> decide

def canonical : List Row := LambdaExplicitObject.canonical.map lift

def reference : List Row :=
  (List.finRange 3).flatMap fun old => (List.finRange 3).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 6).map fun client => (old, new, a, b, client)

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  have coverage := LambdaExplicitObject.canonical_covers (project row)
  obtain ⟨source, selected, same⟩ := List.mem_map.mp coverage
  apply List.mem_map.mpr
  refine ⟨lift source, List.mem_map_of_mem lift selected, ?_⟩
  simpa [observed, project_lift] using same

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    30 ≤ schedule.length := by
  have reduced : ∀ row : LambdaExplicitObject.Row,
      LambdaExplicitObject.observed row ∈ (schedule.map project).map LambdaExplicitObject.observed := by
    intro row
    have included := covered (lift row)
    simpa [observed, project_lift, List.map_map, Function.comp_def] using included
  simpa using LambdaExplicitObject.minimum_rows (schedule.map project) reduced

theorem canonical_size : canonical.length = 30 := rfl
set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 216 := rfl

end AbiLean.LambdaConstObject
