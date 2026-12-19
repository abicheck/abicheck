import AbiLean.Layout
import AbiLean.PackIndexing

/- Linux x86-64, ordinary sequential records, one-byte char and four-byte
   int with four-byte alignment. Width is the extent of the new char array.
   Each family/count fixes the old provider. Layout arithmetic assumes that
   all extents fit in the target and the compiler accepts the declarations. -/
namespace AbiLean.FamilyReduction

open AbiLean.Layout (alignUp)

inductive Family where
  | nested | template | templateStatic
  deriving DecidableEq

structure Variant where
  family : Family
  count : Nat
  width : Nat
  deriving DecidableEq

/-- C places value after tag and aux. C++ appends extra after the int, or
    declares it static so it occupies no space in an instance. -/
def stride : Family → Nat → Nat
  | .nested, w => alignUp (1 + w) 4 + 4
  | .template, w => alignUp (4 + w) 4
  | .templateStatic, _ => 4

theorem nested_stride (w : Nat) : stride .nested w = 8 + 4 * (w / 4) := by
  simp only [stride, alignUp]
  omega

theorem template_stride (w : Nat) : stride .template w = 4 + 4 * ((w + 3) / 4) := by
  simp only [stride, alignUp]
  omega

/-- The byte offset used by the consumer. The nested leaf ends with value,
    while Packet in C++ has a tail int immediately after all Box instances. -/
def offset (x : Variant) : Nat :=
  let s := stride x.family x.width
  match x.family with
  | .nested => 4 + (x.count - 1) * s + (s - 4)
  | _ => x.count * s

/-- Independently of where the array starts, the selected int is at
    the end of the packet. This justifies the planner's common formula. -/
theorem offset_eq (x : Variant) (hn : 0 < x.count) :
    offset x = x.count * stride x.family x.width := by
  obtain ⟨f, n, w⟩ := x
  cases f with
  | template | templateStatic => rfl
  | nested =>
    change 0 < n at hn
    have prod := Nat.succ_mul (n - 1) (stride .nested w)
    rw [Nat.succ_eq_add_one, Nat.sub_add_cancel hn] at prod
    simp only [offset, nested_stride] at *
    omega

def packetSize (x : Variant) : Nat := 4 + x.count * stride x.family x.width

abbrev Key := Family × Nat × Nat × Nat × Nat

def key (x : Variant) : Key :=
  (x.family, x.count, stride x.family x.width, offset x, packetSize x)

/-- The least positive width in the alignment class. -/
def first : Family → Nat → Nat
  | .nested, w => max 1 (4 * (w / 4))
  | .template, w => 1 + 4 * ((w - 1) / 4)
  | .templateStatic, _ => 1

def representative (x : Variant) : Variant :=
  {x with width := first x.family x.width}

theorem first_bounds (f : Family) (w : Nat) (hw : 0 < w) :
    0 < first f w ∧ first f w ≤ w := by
  cases f <;> simp only [first] <;> omega

theorem stride_preserved (f : Family) (w : Nat) (hw : 0 < w) :
    stride f (first f w) = stride f w := by
  cases f <;> simp only [first, stride, alignUp] <;> omega

theorem first_eq_of_stride {f : Family} {u v : Nat} (hu : 0 < u) (hv : 0 < v)
    (h : stride f u = stride f v) : first f u = first f v := by
  cases f <;> simp only [first, stride, alignUp] at * <;> omega

theorem preserves (x : Variant) (hx : 0 < x.width) :
    key (representative x) = key x := by
  simp only [key, representative, offset, packetSize, stride_preserved x.family x.width hx]

theorem same_class {x y : Variant} (hx : 0 < x.width) (hy : 0 < y.width) :
    key x = key y ↔ representative x = representative y := by
  constructor
  · obtain ⟨f, n, u⟩ := x
    obtain ⟨g, m, v⟩ := y
    simp only [key, Prod.mk.injEq]
    rintro ⟨rfl, rfl, h, _⟩
    simp only [representative, first_eq_of_stride hx hy h]
  · intro h
    rw [← preserves x hx, ← preserves y hy, h]

theorem least_width {x y : Variant} (hx : 0 < x.width) (hy : 0 < y.width)
    (same : key x = key y) : (representative x).width ≤ y.width := by
  rw [(same_class hx hy).mp same]
  exact (first_bounds y.family y.width hy).2

def full : List Variant :=
  [Family.nested, .template, .templateStatic].flatMap fun f =>
    [2, 5].flatMap fun n => (List.range 11).map fun i => ⟨f, n, i + 1⟩

def selected : List Variant := full.filter fun x => decide (representative x = x)

theorem mem_full (x : Variant) :
    x ∈ full ↔ (x.count = 2 ∨ x.count = 5) ∧ 0 < x.width ∧ x.width ≤ 11 := by
  obtain ⟨f, n, w⟩ := x
  have mem : f ∈ [Family.nested, .template, .templateStatic] := by cases f <;> decide
  simp only [full, List.mem_flatMap, List.mem_map, List.mem_range, Variant.mk.injEq]
  constructor
  · rintro ⟨_, _, _, hn, i, hi, rfl, rfl, rfl⟩
    exact ⟨by simpa using hn, by omega, by omega⟩
  · rintro ⟨hn, hw, bound⟩
    exact ⟨f, mem, n, by simpa using hn, w - 1, by omega, rfl, rfl, by omega⟩

theorem selected_subset : selected ⊆ full := fun _ h => (List.mem_filter.mp h).1

theorem represents (x : Variant) (hx : x ∈ full) : representative x ∈ selected := by
  obtain ⟨count, pos, bound⟩ := (mem_full x).mp hx
  obtain ⟨hp, le⟩ := first_bounds x.family x.width pos
  have fixes := (same_class (x := representative x) (y := x) hp pos).mp (preserves x pos)
  exact List.mem_filter.mpr
    ⟨(mem_full _).mpr ⟨count, hp, Nat.le_trans le bound⟩, decide_eq_true fixes⟩

theorem covers (x : Variant) (hx : x ∈ full) : key x ∈ selected.map key :=
  List.mem_map.mpr ⟨representative x, represents x hx, preserves x ((mem_full x).mp hx).2.1⟩

theorem sizes : full.length = 66 ∧ selected.length = 14 := by decide +kernel

set_option maxHeartbeats 2000000 in
theorem minimum (schedule : List Variant)
    (coversAll : ∀ x ∈ full, key x ∈ schedule.map key) : 14 ≤ schedule.length := by
  have distinct : (selected.map key).Nodup := by decide +kernel
  have included : selected.map key ⊆ schedule.map key := by
    intro k hk
    obtain ⟨x, hx, rfl⟩ := List.mem_map.mp hk
    exact coversAll x (selected_subset hx)
  simpa [sizes.2] using PackIndexing.required_length _ _ distinct included

/-- One frontend and evidence profile at a time. The observation may carry
    the full attributed result, including every seeded fault outcome.
    Preserve the set of answers per key. Multiplicities are outside this
    projection because each represented class is replayed only once. -/
def Retains {A : Type} (observe : Variant → A) : Prop :=
  ∀ k answer,
    (∃ x ∈ full, key x = k ∧ observe x = answer) ↔
    (∃ x ∈ selected, key x = k ∧ observe x = answer)

/-- This finite test is both necessary and sufficient. Each equal-key
    candidate in the selected list must be the canonical witness itself. -/
theorem replay_iff {A : Type} (observe : Variant → A) :
    Retains observe ↔ ∀ x ∈ full, observe (representative x) = observe x := by
  constructor
  · intro kept x hx
    obtain ⟨y, hy, eq, ans⟩ := (kept (key x) (observe x)).mp ⟨x, hx, rfl, rfl⟩
    have fix : representative y = y := of_decide_eq_true (List.mem_filter.mp hy).2
    have same := (same_class ((mem_full y).mp (selected_subset hy)).2.1
      ((mem_full x).mp hx).2.1).mp eq
    rw [← same, fix, ans]
  · intro replay k answer
    constructor
    · rintro ⟨x, hx, rfl, rfl⟩
      exact ⟨_, represents x hx, preserves x ((mem_full x).mp hx).2.1, replay x hx⟩
    · rintro ⟨x, hx, hk, ha⟩
      exact ⟨x, selected_subset hx, hk, ha⟩

/-- No replay is needed for an observation known to factor through the key. -/
theorem transfer {A : Type} (observe : Variant → A) (read : Key → A)
    (factors : ∀ x ∈ full, observe x = read (key x)) : Retains observe := by
  apply (replay_iff observe).mpr
  intro x hx
  rw [factors _ (selected_subset (represents x hx)), preserves x ((mem_full x).mp hx).2.1, factors x hx]

/-- A checker defect triggered exclusively at width two escapes the compact
    run. Geometry alone cannot discharge the observation premise. -/
theorem width_sensitive_fault : ¬Retains (fun x => x.width == 2) := by
  intro kept
  have bad := (replay_iff _).mp kept ⟨.nested, 2, 2⟩
    ((mem_full _).mpr (by decide))
  exact (by decide : false ≠ true) bad

end AbiLean.FamilyReduction
