import AbiLean.SysvBitFieldTransport

/- Natural SysV LP64 records and arrays of records containing the flat
   ordinary scalars and unsigned bit-fields in SysvBitFieldTransport. -/
namespace AbiLean.SysvNestedBitFields

open AbiLean.ApiBasis.Record
open AbiLean.SysvBitFieldTransport (Field bits laneWord)
open AbiLean.SysvCallAllocation (Arg)

inductive Item
  | leaf (field : Field)
  /-- A nested record, or an array of records if countMinusOne is positive. -/
  | group (countMinusOne : Nat) (first : Item) (rest : List Item)

structure Entry where
  member : Member
  leaves : List (Member × Nat)

def shape (entries : List Entry) : Decl := { members := entries.map Entry.member }

def translate (byBits : Nat) (leaves : List (Member × Nat)) : List (Member × Nat) :=
  leaves.map fun (m, bit) => (m, byBits + bit)

theorem translate_compose (outer inner : Nat) (leaves : List (Member × Nat)) :
    translate outer (translate inner leaves) = translate (outer + inner) leaves := by
  simp [translate, List.map_map, Function.comp_def, Nat.add_assoc]

def place : Nat → List Entry → List (Member × Nat)
  | _, [] => []
  | cursor, entry :: rest =>
    let start := entry.member.start false cursor
    translate start entry.leaves ++ place (start + entry.member.width) rest

def arrayLeaves (stride count : Nat) (leaves : List (Member × Nat)) : List (Member × Nat) :=
  (List.range count).flatMap fun i => translate (8 * (i * stride)) leaves

def groupEntry (count : Nat) (entries : List Entry) : Entry :=
  let d := shape entries
  ⟨{ name := "", rep := .record "", size := d.size, align := d.align, count },
    arrayLeaves d.size count (place 0 entries)⟩

mutual
  def entry : Item → Entry
    | .leaf f => ⟨f.member, [(f.member, 0)]⟩
    | .group n h t => groupEntry (n + 1) (entry h :: entries t)

  def entries : List Item → List Entry
    | [] => []
    | h :: t => entry h :: entries t
end

def extent (items : List Item) : Decl := shape (entries items)

def positioned (items : List Item) : List (Member × Nat) := place 0 (entries items)

/-- Layout of a flat record still uses the established bit-field cursor. -/
theorem place_flat (fields : List Field) (cursor : Nat) :
    place cursor (entries (fields.map Item.leaf)) =
      placeFrom false cursor (fields.map Field.member) := by
  induction fields generalizing cursor with
  | nil => rfl
  | cons f rest ih => simp [entries, entry, place, translate, placeFrom, ih]

/-- A child retains the full padded size and alignment of its own declaration.
    The next sibling starts after that extent, even when the tail holds no bits. -/
theorem group_end (cursor count : Nat) (children : List Entry) :
    let child := groupEntry count children
    child.member.start false cursor + child.member.width =
      AbiLean.Layout.alignUp cursor (8 * (shape children).align) + (8 * ((shape children).size * count)) :=
  rfl

theorem element_position (stride count i start : Nat) (leaves : List (Member × Nat))
    (m : Member) (hasIndex : i < count) (member : (m, start) ∈ leaves) :
    (m, 8 * (i * stride) + start) ∈ arrayLeaves stride count leaves := by
  apply List.mem_flatMap.mpr
  exact ⟨i, List.mem_range.mpr hasIndex, List.mem_map.mpr ⟨(m, start), member, rfl⟩⟩

/-- The parent's entire positioned summary is preserved by substituting a
    child with the same padded shape and positioned leaves. -/
theorem substitute (cursor : Nat) (a b : Entry) (tail : List Entry)
    (size : a.member.width = b.member.width)
    (placement : ∀ p, a.member.start false p = b.member.start false p)
    (positions : a.leaves = b.leaves) :
    place cursor (a :: tail) = place cursor (b :: tail) := by
  simp only [place, size, placement, positions]

def lower (items : List Item) : Arg :=
  let slots := ((extent items).size + 7) / 8
  if 2 < slots then .memory slots
  else .classified slots ((List.range slots).filterMap fun lane => laneWord lane (positioned items))

def integer : Item := .leaf (.scalar .u32)
def floating : Item := .leaf (.scalar .f32)
def double : Item := .leaf (.scalar .f64)
def narrow : Item := .leaf (bits .int 5)
def wide : Item := .leaf (bits .wide 6)
def barrier : Item := .leaf (.barrier .wide)

def left : List Item := [.group 0 floating [narrow]]
def right : List Item := [.group 0 narrow [floating]]

/-- Even equal size, alignment and placement in isolation can conceal an
    ABI change when the child is embedded after a four-byte prefix. -/
theorem equal_child_transport_insufficient :
    (extent left).size = (extent right).size ∧
    (extent left).align = (extent right).align ∧
    lower left = lower right ∧
    lower (integer :: left) = .classified 2 [.int, .int] ∧
    lower (integer :: right) = .classified 2 [.int, .fp] := by decide

def fixtures : List (String × List Item) :=
  [("nested-integer", [.group 0 narrow []]),
   ("shifted-integer-integer", integer :: left),
   ("shifted-integer-sse", integer :: right),
   ("nested-sse-integer", [double, .group 0 narrow []]),
   ("child-sse", [.group 0 floating [barrier]]),
   ("array-sse", [.group 1 floating [barrier]]),
   ("array-integer", [.group 1 narrow []]),
   ("array-stack-three", [.group 2 wide []]),
   ("array-stack-four", [.group 3 wide []]),
   ("child-tail-padding", [.group 0 narrow [barrier], narrow]),
   ("deeply-nested", [integer, .group 0 (.group 0 narrow []) [floating]])]

def basis : List (String × List Item) := fixtures.filter fun row =>
  row.1 ∉ ["array-integer", "child-tail-padding", "deeply-nested"]

def key (row : String × List Item) : Arg := lower row.2
def entryKey (row : String × List Item) := (SysvCallAllocation.step ⟨0, 0, 0⟩ (key row)).1

def resultKey (row : String × List Item) :=
  SysvAggregateClassification.resultRegisters (key row)

def resultBasis : List (String × List Item) := basis.filter (·.1 != "array-stack-four")

theorem basis_count : basis.length = 8 := by decide
theorem result_basis_count : resultBasis.length = 7 := by decide

theorem basis_covers (row : String × List Item) (member : row ∈ fixtures) :
    key row ∈ basis.map key := by
  have checked : fixtures.all (fun r => decide (key r ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked row member)

theorem basis_in_call_context (row : String × List Item) (member : row ∈ fixtures)
    (state : SysvCallAllocation.State) (before after : List Arg) :
    ∃ representative ∈ basis,
      SysvCallAllocation.allocate state (before ++ key row :: after) =
      SysvCallAllocation.allocate state (before ++ key representative :: after) := by
  obtain ⟨representative, selected, same⟩ := List.mem_map.mp (basis_covers row member)
  exact ⟨representative, selected, by rw [same]⟩

theorem result_basis_covers (row : String × List Item) (member : row ∈ fixtures) :
    resultKey row ∈ resultBasis.map resultKey := by
  have checked : fixtures.all (fun r => decide (resultKey r ∈ resultBasis.map resultKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked row member)

theorem argument_minimum (schedule : List (String × List Item))
    (covers : ∀ row ∈ fixtures, entryKey row ∈ schedule.map entryKey) : 8 ≤ schedule.length := by
  have unique : (basis.map entryKey).Nodup := by decide
  have subset : basis.map entryKey ⊆ schedule.map entryKey := by
    intro arg member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp selected).1
  simpa only [basis_count, List.length_map] using PackIndexing.required_length _ _ unique subset

theorem result_minimum (schedule : List (String × List Item))
    (covers : ∀ row ∈ fixtures, resultKey row ∈ schedule.map resultKey) : 7 ≤ schedule.length := by
  have unique : (resultBasis.map resultKey).Nodup := by decide
  have subset : resultBasis.map resultKey ⊆ schedule.map resultKey := by
    intro route member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp (List.mem_filter.mp selected).1).1
  simpa only [result_basis_count, List.length_map] using PackIndexing.required_length _ _ unique subset

def csvRow (name : String) (items : List Item) : String :=
  AbiLean.SysvBitFieldTransport.layoutCsvRow name (extent items) (positioned items) (lower items)

end AbiLean.SysvNestedBitFields
