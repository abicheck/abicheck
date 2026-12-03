import AbiLean.ThreeCallableLevels

namespace AbiLean.CallableConventionDepth

private def pairs (states : List α) : List (α × α) :=
  states.flatMap fun old => states.map (old, ·)

private def observePair (project : α → β) (row : α × α) : β × β :=
  (project row.1, project row.2)

private theorem rectangular_length (left right : List α) :
    (left.flatMap fun old => right.map (old, ·)).length = left.length * right.length := by
  induction left with
  | nil => simp
  | cons head tail ih => simp [ih, Nat.succ_mul, Nat.add_comm]

private theorem pairs_length (states : List α) :
    (pairs states).length = states.length * states.length := rectangular_length states states

private theorem observed_pairs (project : α → β) (states : List α) :
    (pairs states).map (observePair project) = pairs (states.map project) := by
  simp [pairs, observePair, List.map_flatMap, List.flatMap_map, List.map_map, Function.comp_def]

private theorem pairs_distinct (states : List α) (unique : states.Nodup) :
    (pairs states).Nodup := by
  apply List.pairwise_flatMap.mpr
  constructor
  · intro fixed _
    apply List.pairwise_map.mpr
    exact unique.imp fun distinct eq => distinct (congrArg Prod.snd eq)
  · apply unique.imp
    intro a b distinct x xMember y yMember eq
    obtain ⟨u, _, rfl⟩ := List.mem_map.mp xMember
    obtain ⟨v, _, rfl⟩ := List.mem_map.mp yMember
    exact distinct (congrArg Prod.fst eq)

private theorem covers (project : α → β) (states : List α)
    (complete : ∀ state, project state ∈ states.map project) (row : α × α) :
    observePair project row ∈ (pairs states).map (observePair project) := by
  rw [observed_pairs]
  exact List.mem_flatMap.mpr ⟨_, complete row.1, List.mem_map.mpr ⟨_, complete row.2, rfl⟩⟩

private theorem minimumRows {α β : Type} [DecidableEq β] [BEq β] [LawfulBEq β]
    (project : α → β) (states : List α) (schedule : List (α × α))
    (unique : (states.map project).Nodup)
    (covered : ∀ row, observePair project row ∈ schedule.map (observePair project)) :
    states.length * states.length ≤ schedule.length := by
  have distinct : ((pairs states).map (observePair project)).Nodup := by
    rw [observed_pairs]
    exact pairs_distinct _ unique
  have subset : (pairs states).map (observePair project) ⊆ schedule.map (observePair project) := by
    intro key member
    obtain ⟨row, _, rfl⟩ := List.mem_map.mp member
    exact covered row
  simpa [pairs_length] using PackIndexing.required_length _ _ distinct subset

namespace FourLevels

abbrev Shape := ThreeCallableLevels.TypeState × Bool
abbrev State := Shape × Bool
abbrev Row := State × State

def shapes : List Shape :=
  ThreeCallableLevels.typeStates.flatMap fun upper => ThreeCallableLevels.bits.map (upper, ·)

def referenceStates : List State :=
  shapes.flatMap fun shape => ThreeCallableLevels.bits.map (shape, ·)

def representatives : List State := shapes.map (·, true)
def canonical : List Row := pairs representatives
def reference : List Row := pairs referenceStates
def observe (row : Row) : Shape × Shape := observePair Prod.fst row

theorem reference_size : reference.length = 1024 := by rw [reference, pairs_length]; decide
theorem canonical_size : canonical.length = 256 := by rw [canonical, pairs_length]; decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  apply covers
  rintro ⟨⟨⟨outer, upper, lower⟩, leaf⟩, spelling⟩
  change ((outer, upper, lower), leaf) ∈ representatives.map Prod.fst
  cases outer <;> cases upper <;> cases lower <;> cases leaf <;> decide

theorem minimum_four_levels (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 256 ≤ schedule.length := by
  exact minimumRows Prod.fst representatives schedule (by decide) covered

end FourLevels

namespace Conventions

-- On the tested x86-64 Linux target, 0 is default, 1 explicit System V,
-- and 2 explicit Microsoft. Only the last changes the convention type.
abbrev State := Fin 3 × Bool × Bool
abbrev Row := State × State
abbrev Shape := Bool × Bool

def shape (state : State) : Shape := (state.1 == 2, state.2.1)

def referenceStates : List State :=
  ([0, 1, 2] : List (Fin 3)).flatMap fun spelling =>
    ThreeCallableLevels.bits.flatMap fun prototype => ThreeCallableLevels.bits.map (spelling, prototype, ·)

def representatives : List State := [(0, false, true), (0, true, true), (2, false, true), (2, true, true)]
def canonical : List Row := pairs representatives
def reference : List Row := pairs referenceStates
def observe (row : Row) : Shape × Shape := observePair shape row

theorem reference_size : reference.length = 144 := by rw [reference, pairs_length]; decide
theorem canonical_size : canonical.length = 16 := by rw [canonical, pairs_length]; decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  apply covers
  rintro ⟨convention, prototype, spelling⟩
  change (convention == 2, prototype) ∈ representatives.map shape
  cases convention == 2 <;> cases prototype <;> decide

theorem minimum_calling_conventions (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 16 ≤ schedule.length := by
  exact minimumRows shape representatives schedule (by decide) covered

end Conventions

namespace Preservation

-- The spellings are default, preserve_most, __preserve_most__,
-- preserve_all, and __preserve_all__ on the tested Clang target.
abbrev State := Fin 5 × Bool × Bool
abbrev Row := State × State
abbrev Shape := Fin 3 × Bool

def convention (spelling : Fin 5) : Fin 3 :=
  if spelling == 0 then 0 else if spelling.val ≤ 2 then 1 else 2

def shape (state : State) : Shape := (convention state.1, state.2.1)

def referenceStates : List State :=
  ([0, 1, 2, 3, 4] : List (Fin 5)).flatMap fun spelling =>
    ThreeCallableLevels.bits.flatMap fun prototype => ThreeCallableLevels.bits.map (spelling, prototype, ·)

def representatives : List State :=
  ([0, 1, 3] : List (Fin 5)).flatMap fun spelling =>
    ThreeCallableLevels.bits.map (spelling, ·, true)

def canonical : List Row := pairs representatives
def reference : List Row := pairs referenceStates
def observe (row : Row) : Shape × Shape := observePair shape row

theorem reference_size : reference.length = 400 := by rw [reference, pairs_length]; decide
theorem canonical_size : canonical.length = 36 := by rw [canonical, pairs_length]; decide

theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  apply covers
  rintro ⟨spelling, prototype, named⟩
  change (convention spelling, prototype) ∈ representatives.map shape
  unfold convention
  split
  · cases prototype <;> decide
  · split <;> cases prototype <;> decide

theorem minimum_preservation_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 36 ≤ schedule.length := by
  exact minimumRows shape representatives schedule (by decide) covered

end Preservation

namespace SwiftAndPreserveNone

-- The spellings are default followed by the plain and underscore attributes
-- for swiftcall, swiftasynccall, and preserve_none.
abbrev State := Fin 7 × Bool × Bool
abbrev Row := State × State
abbrev Shape := Fin 4 × Bool

def convention (spelling : Fin 7) : Fin 4 :=
  if spelling == 0 then 0 else
  if spelling.val ≤ 2 then 1 else
  if spelling.val ≤ 4 then 2 else 3

def shape (state : State) : Shape := (convention state.1, state.2.1)

def referenceStates : List State :=
  ([0, 1, 2, 3, 4, 5, 6] : List (Fin 7)).flatMap fun spelling =>
    ThreeCallableLevels.bits.flatMap fun prototype => ThreeCallableLevels.bits.map (spelling, prototype, ·)

def representatives : List State :=
  ([0, 1, 3, 5] : List (Fin 7)).flatMap fun spelling =>
    ThreeCallableLevels.bits.map (spelling, ·, true)

def canonical : List Row := pairs representatives
def reference : List Row := pairs referenceStates
def observe (row : Row) : Shape × Shape := observePair shape row

theorem reference_size : reference.length = 784 := by rw [reference, pairs_length]; decide
theorem canonical_size : canonical.length = 64 := by rw [canonical, pairs_length]; decide
theorem canonical_covers (row : Row) : observe row ∈ canonical.map observe := by
  apply covers
  rintro ⟨spelling, prototype, named⟩
  change (convention spelling, prototype) ∈ representatives.map shape
  unfold convention
  split
  · cases prototype <;> decide
  · split
    · cases prototype <;> decide
    · split <;> cases prototype <;> decide

theorem minimum_swift_and_preserve_none_rows (schedule : List Row)
    (covered : ∀ row, observe row ∈ schedule.map observe) : 64 ≤ schedule.length := by
  exact minimumRows shape representatives schedule (by decide) covered

end SwiftAndPreserveNone
end AbiLean.CallableConventionDepth
