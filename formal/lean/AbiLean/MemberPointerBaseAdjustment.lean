import AbiLean.PackIndexing

namespace AbiLean.MemberPointerBaseAdjustment

/-- The release coordinates are base order and alias spelling. -/
abbrev Release := Bool × Bool
abbrev Scenario := Release × Release
abbrev Key := Bool × Bool

def layout (row : Scenario) : Key := (row.1.1, row.2.1)

def keys : List Key := [(false, false), (false, true), (true, false), (true, true)]

def canonical (key : Key) : Scenario := ((key.1, false), (key.2, false))

def compact : List Scenario := keys.map canonical

def spellings (order : Bool) : List Release := [(order, false), (order, true)]

def reference : List Scenario := keys.flatMap fun (old, new) =>
  (spellings old).flatMap fun before => (spellings new).map (before, ·)

def observed (row : Scenario) : (Nat × Nat) × (Nat × Nat × Nat × Nat) × Bool :=
  let (old, new) := layout row
  let moved := old != new
  let offsets := (if old then 0 else 4, if new then 0 else 4)
  (offsets, (23, if moved then 11 else 23, 23, 31), moved)

theorem keys_complete (key : Key) : key ∈ keys := by
  obtain ⟨old, new⟩ := key
  cases old <;> cases new <;> decide

theorem reference_size : reference.length = 16 := by decide

theorem compact_size : compact.length = 4 := by decide

theorem compact_preserves (row : Scenario) :
    ∃ retained ∈ compact, observed retained = observed row :=
  ⟨canonical (layout row), List.mem_map_of_mem canonical (keys_complete (layout row)), rfl⟩

theorem observed_separates_layouts (a b : Scenario)
    (same : observed a = observed b) : layout a = layout b := by
  obtain ⟨⟨ao, aos⟩, ⟨an, ans⟩⟩ := a
  obtain ⟨⟨bo, bos⟩, ⟨bn, bns⟩⟩ := b
  cases ao <;> cases an <;> cases bo <;> cases bn <;> simp_all [observed, layout]

theorem minimum_rows (schedule : List Scenario)
    (covered : ∀ row : Scenario, observed row ∈ schedule.map observed) :
    4 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 4 := by decide
  have coversKeys : keys ⊆ schedule.map layout := by
    intro key _
    obtain ⟨row, included, same⟩ := List.mem_map.mp (covered (canonical key))
    exact List.mem_map.mpr ⟨row, included, observed_separates_layouts row (canonical key) same⟩
  simpa [size] using PackIndexing.required_length keys (schedule.map layout) distinct coversKeys

end AbiLean.MemberPointerBaseAdjustment
