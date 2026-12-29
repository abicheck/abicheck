import AbiLean.ClangOptions

namespace AbiLean.ClangJointABI

open ClangOptions

/-- Target, packing, enum width, and wchar width. -/
abbrev Target := Fin 3
abbrev Key := Target × Bool × Bool × Bool
abbrev Cell := Target × History × History × History

def key (cell : Cell) : Key :=
  (cell.1, effective cell.2.1, effective cell.2.2.1, effective cell.2.2.2)

def canonical (k : Key) : Cell :=
  (k.1, single k.2.1, single k.2.2.1, single k.2.2.2)

private def bits := [false, true]
private def histories := [History.baseline, .variant, .cancel, .reenable]

def keys : List Key :=
  (List.finRange 3).flatMap fun t => bits.flatMap fun p => bits.flatMap fun e =>
    bits.map fun w => (t,p,e,w)

def full : List Cell :=
  (List.finRange 3).flatMap fun t => histories.flatMap fun p => histories.flatMap fun e =>
    histories.map fun w => (t,p,e,w)

def basis : List Cell := keys.map canonical

theorem key_complete (k : Key) : k ∈ keys := by
  obtain ⟨t,p,e,w⟩ := k
  cases p <;> cases e <;> cases w <;> revert t <;> decide

theorem key_canonical (k : Key) : key (canonical k) = k := by
  obtain ⟨t,p,e,w⟩ := k
  cases p <;> cases e <;> cases w <;> rfl

theorem basis_covers (c : Cell) :
    canonical (key c) ∈ basis ∧ key (canonical (key c)) = key c :=
  ⟨List.mem_map.mpr ⟨_, key_complete _, rfl⟩, key_canonical _⟩

set_option maxRecDepth 4096 in
theorem counts : full.length = 192 ∧ basis.length = 24 := by decide

def multiplicity (k : Key) : Nat := full.countP fun c => key c == k

set_option maxRecDepth 4096 in
theorem uniform_multiplicity (k : Key) : multiplicity k = 8 := by
  obtain ⟨t,p,e,w⟩ := k
  cases p <;> cases e <;> cases w <;> revert t <;> decide

/-- Whether an effective setting differs from the released baseline. -/
def changesSettings (c : Cell) : Bool :=
  let (_, pack, shortEnum, shortWchar) := key c
  pack || shortEnum || shortWchar

set_option maxRecDepth 4096 in
theorem partition_counts :
    full.countP changesSettings = 168 ∧
    full.countP (fun c => !changesSettings c) = 24 ∧
    basis.countP changesSettings = 21 ∧
    basis.countP (fun c => !changesSettings c) = 3 := by decide

/-- A packed enum starts after the tag, followed by the wchar field.
    Natural field alignment is still relevant to SysV register classification. -/
def packedUnaligned (shortEnum shortWchar : Bool) : Bool :=
  let e := if shortEnum then 1 else 4
  let w := if shortWchar then 2 else 4
  decide (1 % e ≠ 0 ∨ (1 + e) % w ≠ 0)

theorem both_widths_restore_alignment (shortEnum shortWchar : Bool) :
    packedUnaligned shortEnum shortWchar = !(shortEnum && shortWchar) := by
  cases shortEnum <;> cases shortWchar <;> decide

/-- Transfer requires that native outcomes agree within each effective key. -/
theorem preserves {Obs : Type} (observe : Cell → Obs)
    (agrees : ∀ c, observe c = observe (canonical (key c))) (c : Cell) :
    observe c ∈ basis.map observe :=
  List.mem_map.mpr ⟨_, (basis_covers c).1, (agrees c).symm⟩

/-- Native observations include the target label and distinguish the keys. -/
theorem minimum {Obs : Type} (observe : Cell → Obs) (schedule : List Cell)
    (separates : ∀ c d, observe c = observe d → key c = key d)
    (covers : ∀ c, observe c ∈ schedule.map observe) : 24 ≤ schedule.length := by
  have subset : keys ⊆ schedule.map key := by
    intro k _
    obtain ⟨d, member, agrees⟩ := List.mem_map.mp (covers (canonical k))
    exact List.mem_map.mpr ⟨d, member, (separates _ _ agrees).trans (key_canonical k)⟩
  have unique : keys.Nodup := by decide
  have size : keys.length = 24 := by decide
  simpa only [size, List.length_map] using PackIndexing.required_length _ _ unique subset

end AbiLean.ClangJointABI
