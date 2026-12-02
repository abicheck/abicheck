import AbiLean.PackIndexing

namespace AbiLean.UsingEnumRetarget

/-- One enumerator name and its two resolved enum owners in release order. -/
abbrev Key := Bool × Bool × Bool

structure Row where
  key : Key
  oldQualified : Bool
  newQualified : Bool

def representative (row : Row) : Row := ⟨row.key, false, false⟩

theorem preserves (row : Row) : (representative row).key = row.key := rfl

def changes_owner (row : Row) : Bool := row.key.2.1 != row.key.2.2

theorem preserves_change (row : Row) :
    changes_owner (representative row) = changes_owner row := rfl

def keys : List Key :=
  [false, true].flatMap fun name =>
    [(name, false, false), (name, false, true), (name, true, false), (name, true, true)]

private theorem key_present (key : Key) : key ∈ keys := by
  obtain ⟨name, old, new⟩ := key
  cases name <;> cases old <;> cases new <;> decide

def canonical : List Row := keys.map fun key => ⟨key, false, false⟩

theorem canonical_covers (row : Row) : row.key ∈ canonical.map Row.key :=
  List.mem_map.mpr ⟨representative row,
    List.mem_map_of_mem (fun key => Row.mk key false false) (key_present row.key), rfl⟩

theorem minimum_rows (schedule : List Row)
    (covered : ∀ key : Key, key ∈ schedule.map Row.key) :
    8 ≤ schedule.length := by
  have unique : keys.Nodup := by decide
  have size : keys.length = 8 := by decide
  simpa [size] using PackIndexing.required_length
    keys (schedule.map Row.key) unique (fun _ _ => covered _)

theorem canonical_size : canonical.length = 8 := rfl

end AbiLean.UsingEnumRetarget
