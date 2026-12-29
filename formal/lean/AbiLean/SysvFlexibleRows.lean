import AbiLean.PackIndexing

/- A fixed eight-byte prefix followed by an incomplete array of rows
   of four-byte unsigned elements. Rows are indexed only within allocated
   storage and the column is present in both declarations. -/
namespace AbiLean.SysvFlexibleRows

inductive Width | two | three | four | eight
  deriving DecidableEq

def Width.columns : Width → Nat
  | .two => 2 | .three => 3 | .four => 4 | .eight => 8

def widths : List Width := [.two, .three, .four, .eight]

def offset (w : Width) (row column : Nat) : Nat :=
  8 + 4 * (row * w.columns + column)

theorem first_row_unchanged (a b : Width) (column : Nat) :
    offset a 0 column = offset b 0 column := by simp [offset]

theorem later_row_unchanged_iff (a b : Width) (row column : Nat) (positive : 0 < row) :
    offset a row column = offset b row column ↔ a.columns = b.columns := by
  constructor
  · intro same
    have sameExtent : row * a.columns = row * b.columns := by
      unfold offset at same
      omega
    exact Nat.eq_of_mul_eq_mul_left positive sameExtent
  · intro same
    simp [offset, same]

structure Fixture where
  old : Width
  new : Width
  row : Nat
  column : Nat
  deriving DecidableEq

def fixtures : List Fixture :=
  widths.flatMap fun old => widths.flatMap fun new =>
    [0, 1, 2].flatMap fun r => [0, 1].map fun c => ⟨old, new, r, c⟩

def key (f : Fixture) : Width × Width × Bool :=
  (f.old, f.new, decide (offset f.old f.row f.column = offset f.new f.row f.column))

def basis : List Fixture :=
  fixtures.filter fun f => f.column == 0 && (f.row == 0 || (f.row == 1 && f.old != f.new))

theorem fixture_count : fixtures.length = 96 := by decide
theorem basis_count : basis.length = 28 := by decide

theorem basis_covers (f : Fixture) (member : f ∈ fixtures) : key f ∈ basis.map key := by
  have checked : fixtures.all (fun r => decide (key r ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

/-- Arbitrary valid row indices reduce to zero or a nonzero representative. -/
theorem basis_for_index (f : Fixture) : key f ∈ basis.map key := by
  let representative : Fixture := ⟨f.old, f.new, if f.row = 0 then 0 else 1, 0⟩
  have wmem (w : Width) : w ∈ widths := by cases w <;> decide
  have row_mem : representative.row ∈ [0, 1, 2] := by
    by_cases h : f.row = 0 <;> simp [representative, h]
  have mem : representative ∈ fixtures := by
    exact List.mem_flatMap.mpr ⟨f.old, wmem f.old, List.mem_flatMap.mpr ⟨f.new, wmem f.new,
      List.mem_flatMap.mpr ⟨representative.row, row_mem,
        List.mem_map.mpr ⟨0, by simp, rfl⟩⟩⟩⟩
  have same : key f = key representative := by
    by_cases h : f.row = 0
    · simp [key, representative, h, first_row_unchanged f.old f.new f.column,
        first_row_unchanged f.old f.new 0]
    · have left := later_row_unchanged_iff f.old f.new f.row f.column (Nat.pos_of_ne_zero h)
      have right := later_row_unchanged_iff f.old f.new 1 0 (by decide)
      simp only [key, representative, if_neg h]
      simp only [left, right]
  rw [same]
  exact basis_covers representative mem

theorem basis_minimum (schedule : List Fixture)
    (covers : ∀ f ∈ fixtures, key f ∈ schedule.map key) : 28 ≤ schedule.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ schedule.map key := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, basis_count] using PackIndexing.required_length _ _ unique subset

def csvRow (f : Fixture) : String :=
  ",".intercalate [toString f.old.columns, toString f.new.columns, toString f.row,
    toString f.column, toString (offset f.old f.row f.column), toString (offset f.new f.row f.column)]

end AbiLean.SysvFlexibleRows
