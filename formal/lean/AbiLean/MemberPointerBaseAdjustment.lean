import AbiLean.PackIndexing

namespace AbiLean.MemberPointerBaseAdjustment

/-- Base order and the independent method and data-member declarator spellings.
    Each compiler replay checks a fixed declarator profile. -/
abbrev Release := Bool × Bool × Bool
abbrev Scenario := Release × Release
abbrev Key := Bool × Bool

def layout (row : Scenario) : Key := (row.1.1, row.2.1)

def keys : List Key := [(false, false), (false, true), (true, false), (true, true)]

def canonical (key : Key) : Scenario := ((key.1, false, false), (key.2, false, false))

def compact : List Scenario := keys.map canonical

def spellings (order : Bool) : List Release :=
  [(order, false, false), (order, false, true), (order, true, false), (order, true, true)]

def reference : List Scenario := keys.flatMap fun (old, new) =>
  (spellings old).flatMap fun before => (spellings new).map (before, ·)

inductive Profile where
  | alias | direct | indirect | references

def exports : Profile → List String
  | .alias | .direct => ["invoke", "read_field"]
  | .indirect => ["invoke", "invoke_direct_slot", "read_direct_slot", "read_slot"]
  | .references => ["invoke", "invoke_rref", "read_direct_lref", "read_lref", "read_rref"]

def extraReads (profile : Profile) (converted : Nat) : List Nat :=
  match profile with
  | .indirect => [converted, converted]
  | .references => [converted, converted, converted]
  | _ => []

def observed (profile : Profile) (row : Scenario) :
    (Nat × Nat) × List Nat × List String :=
  let (old, new) := layout row
  let moved := old != new
  let offsets := (if old then 0 else 4, if new then 0 else 4)
  let converted := if moved then 11 else 23
  (offsets, [23, converted, 23, 31, converted, 23, 37, 0] ++ extraReads profile converted,
    if moved then exports profile else [])

theorem keys_complete (key : Key) : key ∈ keys := by
  obtain ⟨old, new⟩ := key
  cases old <;> cases new <;> decide

theorem reference_size : reference.length = 64 := by decide

theorem compact_size : compact.length = 4 := by decide

theorem compact_preserves (profile : Profile) (row : Scenario) :
    ∃ retained ∈ compact, observed profile retained = observed profile row :=
  ⟨canonical (layout row), List.mem_map_of_mem canonical (keys_complete (layout row)), rfl⟩

theorem observed_separates_layouts (profile : Profile) (a b : Scenario)
    (same : observed profile a = observed profile b) : layout a = layout b := by
  obtain ⟨⟨ao, aos, aof⟩, ⟨an, ans, anf⟩⟩ := a
  obtain ⟨⟨bo, bos, bof⟩, ⟨bn, bns, bnf⟩⟩ := b
  cases ao <;> cases an <;> cases bo <;> cases bn <;> simp_all [observed, layout]

theorem minimum_rows (profile : Profile) (schedule : List Scenario)
    (covered : ∀ row : Scenario, observed profile row ∈ schedule.map (observed profile)) :
    4 ≤ schedule.length := by
  have distinct : keys.Nodup := by decide
  have size : keys.length = 4 := by decide
  have coversKeys : keys ⊆ schedule.map layout := by
    intro key _
    obtain ⟨row, included, same⟩ := List.mem_map.mp (covered (canonical key))
    exact List.mem_map.mpr
      ⟨row, included, observed_separates_layouts profile row (canonical key) same⟩
  simpa [size] using PackIndexing.required_length keys (schedule.map layout) distinct coversKeys

end AbiLean.MemberPointerBaseAdjustment
