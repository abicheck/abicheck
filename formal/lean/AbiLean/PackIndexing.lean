import AbiLean.ParameterInteractions

namespace AbiLean.PackIndexing

/-- The parameter shape and the two selected types, in release order.
    The compiler checks that each spelling denotes its chosen type. -/
abbrev Key := Fin 4 × Bool × Bool
abbrev Scenario := ParameterInteractions.Cell (fun _ : Key => 1) × Bool

def observed (row : Scenario) : Key := row.1.1

def compact (row : Scenario) : Scenario :=
  (ParameterInteractions.representative row.1, false)

theorem preserves (row : Scenario) : observed (compact row) = observed row := rfl

/-- The per-export finding follows the two selected types. The replay checks
    this correspondence for every represented C-linkage declaration. -/
def parameterChanged (row : Scenario) : Bool :=
  let (_, oldType, newType) := observed row
  oldType != newType

theorem preserves_parameter_change (row : Scenario) :
    parameterChanged (compact row) = parameterChanged row := rfl

def keys : List Key :=
  (List.finRange 4).flatMap fun shape =>
    [(shape, false, false), (shape, false, true), (shape, true, false), (shape, true, true)]

theorem keys_complete (key : Key) : key ∈ keys := by
  obtain ⟨shape, old, new⟩ := key
  have limit : shape.val < (List.finRange 4).length := by simp
  have included : shape ∈ List.finRange 4 := by
    simpa using List.getElem_mem limit
  cases old <;> cases new <;> simp [keys, List.mem_flatMap, included]

private theorem required_length
    {α : Type} [DecidableEq α] [BEq α] [LawfulBEq α]
    (required available : List α) (unique : required.Nodup)
    (covered : required ⊆ available) : required.length ≤ available.length := by
  induction required generalizing available with
  | nil => simp
  | cons head tail ih =>
    obtain ⟨absent, distinct⟩ := List.nodup_cons.mp unique
    have head_mem := covered (List.mem_cons_self ..)
    have tail_covered : tail ⊆ available.erase head := by
      intro x mem
      have ne : x ≠ head := fun eq => absent (eq ▸ mem)
      exact (List.mem_erase_of_ne ne).2 (covered (List.mem_cons_of_mem _ mem))
    have bound := ih (available.erase head) distinct tail_covered
    have size := List.length_erase_of_mem head_mem
    have positive := List.length_pos_of_mem head_mem
    simp only [List.length_cons]
    omega

/-- Each scenario supplies a single key, so duplicates cannot replace a
    missing shape and ordered type pair. -/
theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ key : Key, key ∈ schedule.map observed) :
    16 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 16 := by decide
  simpa [size] using required_length keys (schedule.map observed) distinct (fun _ _ => covered _)

def canonical (key : Key) : Scenario := (⟨key, 0⟩, false)

theorem canonical_schedule_covers (key : Key) :
    key ∈ (keys.map canonical).map observed := by
  exact List.mem_map.mpr ⟨canonical key, List.mem_map_of_mem canonical (keys_complete key), rfl⟩

theorem canonical_schedule_size : (keys.map canonical).length = 16 := by decide

end AbiLean.PackIndexing
