import AbiLean.PackIndexing

namespace AbiLean.CallablePackIndexSlots

/-- The key retains the slot profile and the two compiler-selected types in
    release order. Each release also has an index spelling and alias spelling. -/
abbrev Key := PackIndexing.Key
abbrev Spelling := Bool × Bool
abbrev Scenario := Key × Spelling × Spelling

def observed (row : Scenario) : Key := row.1

def canonical (key : Key) : Scenario := (key, (false, false), (false, false))

theorem preserves (row : Scenario) : observed (canonical (observed row)) = observed row := rfl

/-- The compiler replay establishes distinct types within each profile and
    validates the correspondence between type identity and alias findings. -/
def changed (row : Scenario) : Bool := row.1.2.1 != row.1.2.2

theorem preserves_change (row : Scenario) : changed (canonical (observed row)) = changed row := rfl

theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ key : Key, key ∈ schedule.map observed) : 16 ≤ schedule.length := by
  have distinct : PackIndexing.keys.Nodup := by decide
  have size : PackIndexing.keys.length = 16 := by decide
  simpa [size] using PackIndexing.required_length PackIndexing.keys
    (schedule.map observed) distinct (fun key _ => covered key)

theorem canonical_covers (key : Key) :
    key ∈ (PackIndexing.keys.map canonical).map observed :=
  List.mem_map.mpr ⟨canonical key, List.mem_map_of_mem canonical
    (PackIndexing.keys_complete key), rfl⟩

theorem canonical_size : (PackIndexing.keys.map canonical).length = 16 := by decide

end AbiLean.CallablePackIndexSlots
