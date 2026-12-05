import AbiLean.PackIndexing

namespace AbiLean.PackIndexArrayReturns

/-- The selected callable identity and the presence of the outer bound. -/
abbrev State := Bool × Bool

/-- Each release also carries the spelling of its pack index expression. -/
abbrev Release := State × Bool
abbrev Scenario := Release × Release
abbrev Key := State × State

def observed (row : Scenario) : Key := (row.1.1, row.2.1)

def edits (row : Scenario) : Bool × Bool :=
  let (old, new) := observed row
  (old.1 != new.1, old.2 != new.2)

def returnChanged (row : Scenario) : Bool :=
  (edits row).1 || (edits row).2

def states : List State :=
  [(false, false), (false, true), (true, false), (true, true)]

def keys : List Key := states.flatMap fun old => states.map (old, ·)

theorem keys_complete (key : Key) : key ∈ keys := by
  obtain ⟨⟨oldType, oldBound⟩, ⟨newType, newBound⟩⟩ := key
  cases oldType <;> cases oldBound <;> cases newType <;> cases newBound <;> decide

def spellings (state : State) : List Release := [(state, false), (state, true)]

def reference : List Scenario := keys.flatMap fun (old, new) =>
  (spellings old).flatMap fun before => (spellings new).map (before, ·)

theorem reference_size : reference.length = 64 := by decide

theorem reference_covers (row : Scenario) : row ∈ reference := by
  obtain ⟨⟨old, oldSpelling⟩, ⟨new, newSpelling⟩⟩ := row
  cases oldSpelling <;> cases newSpelling <;>
    exact List.mem_flatMap.mpr ⟨(old, new), keys_complete (old, new), by simp [spellings]⟩

def canonical (key : Key) : Scenario := ((key.1, false), (key.2, false))

def compact : List Scenario := keys.map canonical

theorem compact_size : compact.length = 16 := by decide

theorem compact_preserves (row : Scenario) :
    ∃ retained ∈ compact, observed retained = observed row ∧
      edits retained = edits row ∧ returnChanged retained = returnChanged row := by
  exact ⟨canonical (observed row), List.mem_map_of_mem canonical (keys_complete (observed row)),
    rfl, rfl, rfl⟩

/-- One comparison supplies one ordered pair, for all three exports. -/
theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ key : Key, key ∈ schedule.map observed) : 16 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 16 := by decide
  simpa [size] using PackIndexing.required_length keys (schedule.map observed) distinct
    (fun _ _ => covered _)

/-- Running only individual edits and identities misses a joint transition. -/
theorem independent_edits_do_not_cover (schedule : List Scenario)
    (oneAxis : ∀ row ∈ schedule, edits row ≠ (true, true)) :
    ((false, false), (true, true)) ∉ schedule.map observed := by
  intro mem
  obtain ⟨row, included, key⟩ := List.mem_map.mp mem
  apply oneAxis row included
  simp [edits, key]

end AbiLean.PackIndexArrayReturns
