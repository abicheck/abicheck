import AbiLean.PackIndexing

namespace AbiLean.CallableSingleEdits

-- None observes equality. Some observes one changed prototype and its direction.
-- The replay holds all other prototypes in their default state.
abbrev Key (depth : Nat) := Option (Fin depth × Bool)
abbrev Row (depth : Nat) := Key depth × Bool × Bool

def atLevel (level : Fin depth) : List (Key depth) :=
  [some (level, false), some (level, true)]

def keys (depth : Nat) : List (Key depth) :=
  none :: (List.finRange depth).flatMap atLevel

def spellings (key : Key depth) : List (Row depth) :=
  [(key, false, false), (key, false, true), (key, true, false), (key, true, true)]

def reference (depth : Nat) : List (Row depth) := (keys depth).flatMap spellings
def canonical (depth : Nat) : List (Row depth) := (keys depth).map (·, true, true)
def observe (row : Row depth) : Key depth := row.1

private theorem flatMap_size (xs : List α) (f : α → List β) (count : Nat)
    (fixed : ∀ x, (f x).length = count) :
    (xs.flatMap f).length = xs.length * count := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp [fixed, ih, Nat.succ_mul, Nat.add_comm]

theorem keys_size (depth : Nat) : (keys depth).length = 2 * depth + 1 := by
  simp [keys, flatMap_size _ atLevel 2 (fun _ => rfl), Nat.mul_comm]

theorem reference_size (depth : Nat) : (reference depth).length = 4 * (2 * depth + 1) := by
  simp [reference, flatMap_size _ spellings 4 (fun _ => rfl), keys_size, Nat.mul_comm]

theorem canonical_size (depth : Nat) : (canonical depth).length = 2 * depth + 1 := by
  simp [canonical, keys_size]

private theorem indices_distinct (depth : Nat) : (List.finRange depth).Nodup := by
  apply List.pairwise_iff_getElem.mpr
  intro i j _ _ before same
  exact (Nat.ne_of_lt before) (by simpa using congrArg Fin.val same)

theorem keys_distinct (depth : Nat) : (keys depth).Nodup := by
  refine List.nodup_cons.mpr ⟨?_, ?_⟩
  · simp [List.mem_flatMap, atLevel]
  · apply List.pairwise_flatMap.mpr
    constructor
    · intro level _; simp [atLevel]
    · apply (indices_distinct depth).imp
      intro a b distinct x hx y hy eq
      simp only [atLevel, List.mem_cons, List.not_mem_nil, or_false] at hx hy
      rcases hx with rfl | rfl <;> rcases hy with rfl | rfl <;> simp_all

theorem keys_complete (key : Key depth) : key ∈ keys depth := by
  cases key with
  | none => simp [keys]
  | some edit =>
    obtain ⟨level, reverse⟩ := edit
    have limit : level.val < (List.finRange depth).length := by simp
    have included : level ∈ List.finRange depth := by simpa using List.getElem_mem limit
    cases reverse <;> simp [keys, List.mem_flatMap, atLevel, included]

theorem canonical_covers (key : Key depth) : key ∈ (canonical depth).map observe := by
  exact List.mem_map.mpr ⟨(key, true, true), List.mem_map_of_mem _ (keys_complete key), rfl⟩

theorem minimum_rows (schedule : List (Row depth))
    (covered : ∀ key : Key depth, key ∈ schedule.map observe) : 2 * depth + 1 ≤ schedule.length := by
  simpa [keys_size] using PackIndexing.required_length
    (keys depth) (schedule.map observe) (keys_distinct depth) (fun key _ => covered key)

end AbiLean.CallableSingleEdits
