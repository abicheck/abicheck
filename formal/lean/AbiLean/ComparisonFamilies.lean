import AbiLean.PackIndexing

namespace AbiLean.ComparisonFamilies

/-- Availability of ordering and equality, in that order. -/
abbrev Release := Bool × Bool

/-- Old release, new release, equality family, rewritten spelling. -/
abbrev Row := Release × Release × Bool × Bool

def releases : List Release := [(false, false), (false, true), (true, false), (true, true)]

def accepts (release : Release) (equality : Bool) : Bool :=
  if equality then release.2 else release.1

def observed (row : Row) : Release × Release × Bool × Bool × Bool :=
  let (old, new, equality, _) := row
  (old, new, equality, accepts old equality, accepts new equality)

def familyRows (equality : Bool) : List Row :=
  releases.flatMap fun old => releases.map fun new => (old, new, equality, false)

def canonical : List Row := [false, true].flatMap familyRows

def reference : List Row :=
  canonical.flatMap fun (old, new, equality, _) =>
    [(old, new, equality, false), (old, new, equality, true)]

private theorem known_release (r : Release) : r ∈ releases := by
  obtain ⟨ordering, equality⟩ := r
  cases ordering <;> cases equality <;> decide

private theorem family_mem (old new : Release) (equality : Bool) :
    (old, new, equality, false) ∈ familyRows equality := by
  exact List.mem_flatMap.mpr ⟨old, known_release old,
    List.mem_map_of_mem _ (known_release new)⟩

theorem canonical_covers (row : Row) : observed row ∈ canonical.map observed := by
  obtain ⟨old, new, equality, _⟩ := row
  change observed (old, new, equality, false) ∈ canonical.map observed
  have family : equality ∈ [false, true] := by cases equality <;> decide
  exact List.mem_map_of_mem observed (List.mem_flatMap.mpr
    ⟨equality, family, family_mem old new equality⟩)

theorem minimum_rows (schedule : List Row)
    (covered : ∀ row : Row, observed row ∈ schedule.map observed) :
    32 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 32 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem minimum_family (equality : Bool) (schedule : List Row)
    (covered : ∀ old new, observed (old, new, equality, false) ∈ schedule.map observed) :
    16 ≤ schedule.length := by
  have unique : ((familyRows equality).map observed).Nodup := by cases equality <;> decide
  have subset : (familyRows equality).map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, inFamily, eq⟩ := List.mem_map.mp member
    obtain ⟨old, _, inOld⟩ := List.mem_flatMap.mp inFamily
    obtain ⟨new, _, form⟩ := List.mem_map.mp inOld
    rw [← eq, ← form]
    exact covered old new
  have size : ((familyRows equality).map observed).length = 16 := rfl
  simpa [size] using PackIndexing.required_length
    ((familyRows equality).map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 32 := rfl
theorem reference_size : reference.length = 64 := rfl

namespace Origins

/-- Availability of both operations and whether equality is user-defaulted. -/
abbrev Variant := Release × Bool
abbrev OriginRow := Variant × Variant × Bool × Bool

def variants : List Variant :=
  releases.flatMap fun release => [false, true].map fun declared => (release, declared)

def observed (row : OriginRow) : Variant × Variant × Bool × Bool × Bool :=
  let (old, new, equality, _) := row
  (old, new, equality, accepts old.1 equality, accepts new.1 equality)

def canonical : List OriginRow :=
  variants.flatMap fun old => variants.flatMap fun new =>
    [false, true].map fun equality => (old, new, equality, false)

def reference : List OriginRow :=
  canonical.flatMap fun (old, new, equality, _) =>
    [(old, new, equality, false), (old, new, equality, true)]

private theorem known_bool (value : Bool) : value ∈ [false, true] := by
  cases value <;> decide

private theorem known_variant (variant : Variant) : variant ∈ variants := by
  obtain ⟨release, declared⟩ := variant
  exact List.mem_flatMap.mpr
    ⟨release, known_release release, List.mem_map_of_mem _ (known_bool declared)⟩

theorem canonical_covers (row : OriginRow) : observed row ∈ canonical.map observed := by
  obtain ⟨old, new, equality, _⟩ := row
  change observed (old, new, equality, false) ∈ canonical.map observed
  exact List.mem_map_of_mem observed (List.mem_flatMap.mpr
    ⟨old, known_variant old, List.mem_flatMap.mpr
      ⟨new, known_variant new, List.mem_map_of_mem _ (known_bool equality)⟩⟩)

set_option maxRecDepth 4096 in
set_option maxHeartbeats 800000 in
theorem minimum_rows (schedule : List OriginRow)
    (covered : ∀ row : OriginRow, observed row ∈ schedule.map observed) :
    128 ≤ schedule.length := by
  have unique : (canonical.map observed).Nodup := by decide
  have subset : canonical.map observed ⊆ schedule.map observed := by
    intro key member
    obtain ⟨row, _, eq⟩ := List.mem_map.mp member
    exact eq ▸ covered row
  have size : (canonical.map observed).length = 128 := rfl
  simpa [size] using PackIndexing.required_length
    (canonical.map observed) (schedule.map observed) unique subset

theorem canonical_size : canonical.length = 128 := rfl
set_option maxRecDepth 4096 in
theorem reference_size : reference.length = 256 := rfl

end Origins

end AbiLean.ComparisonFamilies
