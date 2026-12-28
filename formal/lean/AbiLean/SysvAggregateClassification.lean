import AbiLean.RecursiveLayout
import AbiLean.SysvCallAllocation

/- Nonempty natural or GNU packed records and arrays of ordinary integer and
   floating scalars. No unions, vectors, x87, bit-fields, inheritance,
   or nontrivial C++ special members. Argument placement is delegated to the
   separately verified SysV call allocator. -/
namespace AbiLean.SysvAggregateClassification

open AbiLean.Layout (alignUp)
open AbiLean.SysvCallAllocation (Arg Word State Slot)

inductive Scalar
  | u8 | u16 | u32 | u64 | f32 | f64
  deriving DecidableEq

def width : Scalar → Nat
  | .u8 => 1
  | .u16 => 2
  | .u32 | .f32 => 4
  | .u64 | .f64 => 8

def word : Scalar → Word
  | .f32 | .f64 => .fp
  | _ => .int

inductive Ty
  | scalar (leaf : Scalar)
  | array (countMinusOne : Nat) (element : Ty)
  | record (first : Ty) (rest : List Ty)
  | packed (first : Ty) (rest : List Ty)

def effective (packed : Bool) (member : RecursiveLayout.Summary) : RecursiveLayout.Summary :=
  if packed then { member with alignment := 1, alignment_pos := by decide } else member

mutual
  def layout : Ty → RecursiveLayout.Summary
    | .scalar leaf =>
      let positive : 0 < width leaf := by cases leaf <;> decide
      ⟨width leaf, width leaf, positive, positive⟩
    | .array n child =>
      let s := layout child
      ⟨(n + 1) * s.size, s.alignment, Nat.mul_pos (by omega) s.size_pos, s.alignment_pos⟩
    | .record first rest =>
      RecursiveLayout.recordSummary (layout first :: memberLayouts false rest) (by simp)
    | .packed first rest =>
      RecursiveLayout.recordSummary (effective true (layout first) :: memberLayouts true rest) (by simp)

  def memberLayouts (packed : Bool) : List Ty → List RecursiveLayout.Summary
    | [] => []
    | first :: rest => effective packed (layout first) :: memberLayouts packed rest
end

structure Piece where
  offset : Nat
  size : Nat
  kind : Word
  deriving DecidableEq

def Piece.shift (start : Nat) (p : Piece) : Piece := { p with offset := start + p.offset }

mutual
  def pieces : Ty → List Piece
    | .scalar leaf => [⟨0, width leaf, word leaf⟩]
    | .array n child =>
      let stride := (layout child).size
      let nested := pieces child
      (List.range (n + 1)).flatMap fun i => nested.map (Piece.shift (i * stride))
    | .record first rest => pieces first ++ place false (layout first).size rest
    | .packed first rest => pieces first ++ place true (layout first).size rest

  def place (packed : Bool) : Nat → List Ty → List Piece
    | _, [] => []
    | endOffset, first :: rest =>
      let s := effective packed (layout first)
      let start := alignUp endOffset s.alignment
      (pieces first).map (Piece.shift start) ++ place packed (start + s.size) rest
end

def touches (lane : Nat) (p : Piece) : Bool :=
  decide (p.offset < 8 * (lane + 1) ∧ 8 * lane < p.offset + p.size)

inductive Lane
  | empty | sse | integer
  deriving DecidableEq

def Lane.merge : Lane → Lane → Lane
  | .integer, _ | _, .integer => .integer
  | .sse, _ | _, .sse => .sse
  | .empty, .empty => .empty

def classifyLane (lane : Nat) (ps : List Piece) : Lane :=
  if ps.any (fun p => touches lane p && p.kind == .int) then .integer
  else if ps.any (fun p => touches lane p && p.kind == .fp) then .sse
  else .empty

/-- The eightbyte merge depends only on the two child summaries at the
    same coordinate. INTEGER wins over SSE and padding adds no class. -/
theorem classifyLane_append (lane : Nat) (left right : List Piece) :
    classifyLane lane (left ++ right) = (classifyLane lane left).merge (classifyLane lane right) := by
  cases hli : left.any (fun p => touches lane p && p.kind == .int) <;>
    cases hri : right.any (fun p => touches lane p && p.kind == .int) <;>
    cases hlf : left.any (fun p => touches lane p && p.kind == .fp) <;>
    cases hrf : right.any (fun p => touches lane p && p.kind == .fp) <;>
    simp [classifyLane, List.any_append, hli, hri, hlf, hrf, Lane.merge]

theorem classifyLane_children (lane : Nat) (children : List (List Piece)) :
    classifyLane lane children.flatten =
      (children.map (classifyLane lane)).foldr Lane.merge .empty := by
  induction children with
  | nil => rfl
  | cons child rest ih => simp [List.flatten_cons, classifyLane_append, ih]

theorem classifyRecord (lane : Nat) (first : Ty) (rest : List Ty) :
    classifyLane lane (pieces (.record first rest)) =
      (classifyLane lane (pieces first)).merge (classifyLane lane (place false (layout first).size rest)) :=
  classifyLane_append lane (pieces first) (place false (layout first).size rest)

theorem classifyArray (lane n : Nat) (child : Ty) :
    classifyLane lane (pieces (.array n child)) =
      ((List.range (n + 1)).map fun i =>
        classifyLane lane ((pieces child).map (Piece.shift (i * (layout child).size)))).foldr
        Lane.merge .empty := by
  change classifyLane lane ((List.range (n + 1)).flatMap fun i =>
    (pieces child).map (Piece.shift (i * (layout child).size))) = _
  simp only [List.flatMap_def, classifyLane_children, List.map_map, Function.comp_def]

/-- A parent needs the child's size, alignment and positioned leaves. It
    can place either such child after an arbitrary prefix without losing the
    classification information of the following fields. -/
theorem interchangeableChild (a b : Ty) (packed : Bool) (endOffset : Nat) (tail : List Ty)
    (size : (layout a).size = (layout b).size)
    (alignment : (layout a).alignment = (layout b).alignment)
    (observed : pieces a = pieces b) :
    place packed endOffset (a :: tail) = place packed endOffset (b :: tail) := by
  cases packed <;> simp [place, effective, size, alignment, observed]

def transportWord : Lane → Option Word
  | .empty => none
  | .sse => some .fp
  | .integer => some .int

def slotsFor (t : Ty) : Nat := ((layout t).size + 7) / 8

/-- Each supported scalar's natural alignment is its width, even when its
    enclosing record permits byte-aligned placement. Use absolute offsets. -/
def Piece.unaligned (p : Piece) : Bool := decide (p.offset % p.size ≠ 0)

def hasUnaligned (t : Ty) : Bool := (pieces t).any Piece.unaligned

theorem record_unaligned (first : Ty) (rest : List Ty) :
    hasUnaligned (.record first rest) =
      (hasUnaligned first || (place false (layout first).size rest).any Piece.unaligned) := by
  simp [hasUnaligned, pieces, List.any_append]

theorem packed_unaligned (first : Ty) (rest : List Ty) :
    hasUnaligned (.packed first rest) =
      (hasUnaligned first || (place true (layout first).size rest).any Piece.unaligned) := by
  simp [hasUnaligned, pieces, List.any_append]

theorem memoryThreshold (t : Ty) : 2 < slotsFor t ↔ 16 < (layout t).size := by
  unfold slotsFor
  omega

def lower (t : Ty) : Arg :=
  let slots := slotsFor t
  if 2 < slots then .memory slots
  else
    let ps := pieces t
    if ps.any Piece.unaligned then .memory slots
    else .classified slots ((List.range slots).filterMap fun lane => transportWord (classifyLane lane ps))

def allocateTypes (state : State) (ts : List Ty) : List (List Slot) × State :=
  SysvCallAllocation.allocate state (ts.map lower)

theorem large_object_stack (s : State) (t : Ty) (large : 2 < slotsFor t) :
    (SysvCallAllocation.step s (lower t)).2 = { s with stack := s.stack + slotsFor t } := by
  simp [lower, large, SysvCallAllocation.step, SysvCallAllocation.fits,
    SysvCallAllocation.registerEligible, SysvCallAllocation.stackSlots]

theorem unaligned_object_stack (s : State) (t : Ty) (unaligned : hasUnaligned t = true) :
    (SysvCallAllocation.step s (lower t)).2 = { s with stack := s.stack + slotsFor t } := by
  by_cases large : 2 < slotsFor t
  · exact large_object_stack s t large
  · simp [lower, large, hasUnaligned] at unaligned ⊢
    simp [unaligned, SysvCallAllocation.step, SysvCallAllocation.fits,
      SysvCallAllocation.registerEligible, SysvCallAllocation.stackSlots]

theorem allocateTypes_append (state : State) (head tail : List Ty) :
    allocateTypes state (head ++ tail) =
      ((allocateTypes state head).1 ++ (allocateTypes (allocateTypes state head).2 tail).1,
       (allocateTypes (allocateTypes state head).2 tail).2) := by
  simp [allocateTypes, List.map_append, SysvCallAllocation.allocate_append]

theorem equivalentLayouts (left right : Ty) (same : lower left = lower right)
    (state : State) (head tail : List Ty) :
    allocateTypes state (head ++ left :: tail) = allocateTypes state (head ++ right :: tail) := by
  simp [allocateTypes, List.map_append, same]

def byte := Ty.scalar .u8
def half := Ty.scalar .u16
def integer := Ty.scalar .u32
def wide := Ty.scalar .u64
def single := Ty.scalar .f32
def double := Ty.scalar .f64

def shiftedLeft := Ty.record integer [.record single [integer]]
def shiftedRight := Ty.record integer [.record integer [single]]

/-- An INTEGER eightbyte on its own loses the position of its floating leaf. -/
theorem isolated_class_insufficient :
    lower (.record single [integer]) = lower (.record integer [single]) ∧
    lower shiftedLeft ≠ lower shiftedRight := by decide

/-- Array counts are encoded as one plus the given value in the AST. -/
def fixtures : List (String × Ty) :=
  [("integer-dominates-float", .record single [integer]),
   ("integer-double", .record (.record byte [half, integer]) [double]),
   ("double-integer", .record double [.record byte [half, integer]]),
   ("float-array", .record (.array 1 single) [double]),
   ("nested-doubles", .record (.record double []) [.record double []]),
   ("double-array", .record (.array 1 double) []),
   ("integer-array", .record (.array 2 integer) []),
   ("tail-padding", .record wide [.record byte [half]]),
   ("three-eightbytes", .record (.array 2 integer) [double]),
   ("four-eightbytes", .record (.array 5 integer) [double]),
   ("nine-eightbytes", .record (.array 7 double) [byte]),
   ("shifted-integer-integer", shiftedLeft),
   ("shifted-integer-sse", shiftedRight)]

def byteFloat := Ty.packed byte [single]
def byteDouble := Ty.packed byte [double]
def doubleByte := Ty.packed double [byte]

def packedFixtures : List (String × Ty) :=
  [("unaligned-float", byteFloat),
   ("unaligned-double", byteDouble),
   ("aligned-float", .packed (.array 3 byte) [single]),
   ("aligned-double", doubleByte),
   ("unaligned-natural-child", .packed byte [.record double []]),
   ("restored-float", .packed (.array 2 byte) [byteFloat]),
   ("nested-in-natural-parent", .record integer [byteFloat]),
   ("restored-double", .packed (.array 6 byte) [byteDouble])]

/-- Even within packed layouts, size and declared alignment do not decide
    transport. The naturally aligned leading double still uses a register. -/
theorem equal_packed_shape_insufficient :
    (layout byteDouble).size = (layout doubleByte).size ∧
    (layout byteDouble).alignment = (layout doubleByte).alignment ∧
    lower byteDouble ≠ lower doubleByte := by decide

/-- Check absolute offsets again at the parent, including array stride. -/
theorem restored_then_unaligned :
    hasUnaligned byteFloat = true ∧
    hasUnaligned (.packed (.array 2 byte) [byteFloat]) = false ∧
    hasUnaligned (.packed (.array 2 byte) [.array 1 byteFloat]) = true := by decide

def fixtureKey (f : String × Ty) : Arg := lower f.2

def fixtureBasis : List (String × Ty) := fixtures.filter fun f =>
  f.1 ∈ ["integer-dominates-float", "integer-double", "double-integer", "float-array",
    "integer-array", "three-eightbytes", "four-eightbytes", "nine-eightbytes"]

theorem fixture_basis_covers (f : String × Ty) (member : f ∈ fixtures) :
    fixtureKey f ∈ fixtureBasis.map fixtureKey := by
  have checked : fixtures.all (fun p => decide (fixtureKey p ∈ fixtureBasis.map fixtureKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem fixture_basis_count : fixtureBasis.length = 8 := by decide

theorem fixture_basis_minimum (selected : List (String × Ty))
    (covers : ∀ f ∈ fixtures, fixtureKey f ∈ selected.map fixtureKey) : 8 ≤ selected.length := by
  have unique : (fixtureBasis.map fixtureKey).Nodup := by decide
  have subset : fixtureBasis.map fixtureKey ⊆ selected.map fixtureKey := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, fixture_basis_count] using PackIndexing.required_length _ _ unique subset

def packedBasis : List (String × Ty) := packedFixtures.filter fun f =>
  f.1 ∈ ["unaligned-float", "unaligned-double", "aligned-float", "aligned-double", "restored-double"]

theorem packed_basis_covers (f : String × Ty) (member : f ∈ packedFixtures) :
    fixtureKey f ∈ packedBasis.map fixtureKey := by
  have checked : packedFixtures.all (fun p => decide (fixtureKey p ∈ packedBasis.map fixtureKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem packed_basis_count : packedBasis.length = 5 := by decide

theorem packed_basis_minimum (selected : List (String × Ty))
    (covers : ∀ f ∈ packedFixtures, fixtureKey f ∈ selected.map fixtureKey) : 5 ≤ selected.length := by
  have unique : (packedBasis.map fixtureKey).Nodup := by decide
  have subset : packedBasis.map fixtureKey ⊆ selected.map fixtureKey := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, packed_basis_count] using PackIndexing.required_length _ _ unique subset

def fixtureTrace (f : String × Ty) : List Slot :=
  (SysvCallAllocation.step ⟨0, 0, 0⟩ (fixtureKey f)).1

theorem fixture_trace_covers (f : String × Ty) (member : f ∈ fixtures) :
    fixtureTrace f ∈ fixtureBasis.map fixtureTrace := by
  obtain ⟨rep, inBasis, same⟩ := List.mem_map.mp (fixture_basis_covers f member)
  exact List.mem_map.mpr ⟨rep, inBasis, by simp [fixtureTrace, same]⟩

theorem fixture_trace_minimum (selected : List (String × Ty))
    (covers : ∀ f ∈ fixtures, fixtureTrace f ∈ selected.map fixtureTrace) : 8 ≤ selected.length := by
  have unique : (fixtureBasis.map fixtureTrace).Nodup := by decide
  have subset : fixtureBasis.map fixtureTrace ⊆ selected.map fixtureTrace := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, fixture_basis_count] using PackIndexing.required_length _ _ unique subset

def transportLabel : Arg → String
  | .classified _ ws => String.mk (ws.map fun w => match w with | .int => 'i' | .fp => 's')
  | .memory _ => "memory"
  | arg => SysvCallAllocation.label arg

def csvRow (name : String) (t : Ty) : String :=
  let s := layout t
  String.intercalate "," [name, toString s.size, toString s.alignment, transportLabel (lower t),
    toString (slotsFor t)]

end AbiLean.SysvAggregateClassification
