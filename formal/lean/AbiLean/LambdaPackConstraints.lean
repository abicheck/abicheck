import AbiLean.LambdaConstraints

namespace AbiLean.LambdaPackConstraints

open LambdaConstraints (Mask roleMask role_acceptance)

abbrev Row := Mask × Mask × Bool × Bool × Fin 8

def summarize (pack : List Bool) : Mask := roleMask (pack.all id) (pack.any id)

/-- For arbitrary Boolean lists, these two unary logical folds see only all/any. -/
theorem pack_acceptance (needAll needAny : Bool) (pack : List Bool) :
    LambdaConstraints.accepts (roleMask needAll needAny) (summarize pack) =
      ((!needAll || pack.all id) && (!needAny || pack.any id)) :=
  role_acceptance needAll needAny (pack.all id) (pack.any id)

/-- Compare every value with the same target before applying the logical folds. -/
theorem value_pack_acceptance (needAll needAny : Bool) (pack : List Int) (target : Int) :
    LambdaConstraints.accepts (roleMask needAll needAny)
      (summarize (pack.map (· == target))) =
      ((!needAll || pack.all (· == target)) && (!needAny || pack.any (· == target))) := by
  simpa [Function.comp_def] using pack_acceptance needAll needAny (pack.map (· == target))

def arguments (client : Fin 8) : List Bool :=
  match client.val with
  | 0 => [false]
  | 1 => []
  | 2 => [true, false]
  | 3 => [true]
  | 4 => [false, true]
  | 5 => [false, false]
  | 6 => [true, true]
  | _ => [true, false, true]

def project (row : Row) : LambdaConstraints.Row :=
  let (old, new, a, b, client) := row
  (old, new, a, b, summarize (arguments client))

def lift (row : LambdaConstraints.Row) : Row :=
  let (old, new, a, b, client) := row
  (old, new, a, b, ⟨client.val, by have := client.isLt; omega⟩)

private theorem split_client (client : Fin 4) :
    client = 0 ∨ client = 1 ∨ client = 2 ∨ client = 3 := by omega

private theorem project_lift (row : LambdaConstraints.Row) : project (lift row) = row := by
  obtain ⟨old, new, a, b, client⟩ := row
  rcases split_client client with h | h | h | h <;> subst client <;> rfl

def observed (row : Row) : Mask × Mask × Bool × Bool :=
  LambdaConstraints.observed (project row)

def canonical : List Row := LambdaConstraints.canonical.map lift

def reference : List Row :=
  (List.finRange 4).flatMap fun old => (List.finRange 4).flatMap fun new =>
    [false, true].flatMap fun a => [false, true].flatMap fun b =>
      (List.finRange 8).map fun client => (old, new, a, b, client)

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  obtain ⟨source, selected, equal⟩ := List.mem_map.mp (LambdaConstraints.canonical_covers (project row))
  exact List.mem_map.mpr ⟨lift source, List.mem_map_of_mem lift selected,
    by simpa [observed, project_lift] using equal⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    39 ≤ schedule.length := by
  have reduced : ∀ row : LambdaConstraints.Row,
      LambdaConstraints.observed row ∈ (schedule.map project).map LambdaConstraints.observed := by
    intro row
    simpa [observed, project_lift, List.map_map, Function.comp_def] using covered (lift row)
  simpa using LambdaConstraints.minimum_rows (schedule.map project) reduced

theorem canonical_size : canonical.length = 39 := rfl

set_option maxRecDepth 8192 in
theorem reference_size : reference.length = 512 := rfl

/-- Compare the same fold with target zero and target one, in release order. -/
def literalOutcome (requireAll reverse : Bool) (client : Fin 8) : Bool × Bool :=
  let values := arguments client
  let evaluate := fun target =>
    if requireAll then values.all (· == target) else values.any (· == target)
  (evaluate reverse, evaluate (!reverse))

def literalCanonical : List (Fin 8) := [0, 1, 2, 3]

theorem literal_covers (requireAll reverse : Bool) (client : Fin 8) :
    literalOutcome requireAll reverse client ∈
      literalCanonical.map (literalOutcome requireAll reverse) := by
  have split : client = 0 ∨ client = 1 ∨ client = 2 ∨ client = 3 ∨
      client = 4 ∨ client = 5 ∨ client = 6 ∨ client = 7 := by omega
  rcases split with h | h | h | h | h | h | h | h <;> subst client <;>
    cases requireAll <;> cases reverse <;> decide

theorem literal_minimum_rows (requireAll reverse : Bool) (schedule : List (Fin 8))
    (covered : ∀ client, literalOutcome requireAll reverse client ∈
      schedule.map (literalOutcome requireAll reverse)) : 4 ≤ schedule.length := by
  have unique : (literalCanonical.map (literalOutcome requireAll reverse)).Nodup := by
    cases requireAll <;> cases reverse <;> decide
  have subset : literalCanonical.map (literalOutcome requireAll reverse) ⊆
      schedule.map (literalOutcome requireAll reverse) := by
    intro key member
    obtain ⟨client, _, equal⟩ := List.mem_map.mp member
    exact equal ▸ covered client
  simpa [literalCanonical] using PackIndexing.required_length
    (literalCanonical.map (literalOutcome requireAll reverse))
    (schedule.map (literalOutcome requireAll reverse)) unique subset

end AbiLean.LambdaPackConstraints
