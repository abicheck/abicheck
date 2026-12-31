import AbiLean.RecursiveLayout
import AbiLean.SysvCallAllocation

/- Nonempty natural or GNU packed records, unions and arrays of ordinary
   integer and floating scalars. No vectors, x87, bit-fields, inheritance,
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
  | union (first : Ty) (rest : List Ty)

def effective (packed : Bool) (member : RecursiveLayout.Summary) : RecursiveLayout.Summary :=
  if packed then { member with alignment := 1, alignment_pos := by decide } else member

def overlaySummary (first : RecursiveLayout.Summary) (rest : List RecursiveLayout.Summary) :
    RecursiveLayout.Summary :=
  let extent := rest.foldr (fun s n => max s.size n) first.size
  let required := rest.foldr (fun s a => max s.alignment a) first.alignment
  have extent_pos : 0 < extent := by
    cases rest with
    | nil => exact first.size_pos
    | cons s tail => exact Nat.lt_of_lt_of_le s.size_pos (Nat.le_max_left _ _)
  have required_pos : 0 < required := by
    cases rest with
    | nil => exact first.alignment_pos
    | cons s tail => exact Nat.lt_of_lt_of_le s.alignment_pos (Nat.le_max_left _ _)
  ⟨alignUp extent required, required,
    Nat.lt_of_lt_of_le extent_pos (Layout.le_alignUp _ _ required_pos), required_pos⟩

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
    | .union first rest => overlaySummary (layout first) (memberLayouts false rest)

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
    | .union first rest => pieces first ++ overlay rest

  def place (packed : Bool) : Nat → List Ty → List Piece
    | _, [] => []
    | endOffset, first :: rest =>
      let s := effective packed (layout first)
      let start := alignUp endOffset s.alignment
      (pieces first).map (Piece.shift start) ++ place packed (start + s.size) rest

  def overlay : List Ty → List Piece
    | [] => []
    | first :: rest => pieces first ++ overlay rest
end

/-- Layout and classification compose at any member boundary, with the
    same cursor advance in the placement pass as in the record layout. -/
theorem place_append (packed : Bool) (start : Nat) (left right : List Ty) :
    place packed start (left ++ right) =
      place packed start left ++
        place packed (RecursiveLayout.endFrom start (memberLayouts packed left)) right := by
  induction left generalizing start with
  | nil => rfl
  | cons child rest ih =>
    simp [place, memberLayouts, RecursiveLayout.endFrom, ih, List.append_assoc]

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

theorem classifyOverlay (lane : Nat) (alternatives : List Ty) :
    classifyLane lane (overlay alternatives) =
      (alternatives.map fun t => classifyLane lane (pieces t)).foldr Lane.merge .empty := by
  induction alternatives with
  | nil => rfl
  | cons first rest ih => simp [overlay, classifyLane_append, ih]

/-- The declared alternatives are classified from their common origin.
    Which member the caller initialized does not enter the lane fold. -/
theorem classifyUnion (lane : Nat) (first : Ty) (rest : List Ty) :
    classifyLane lane (pieces (.union first rest)) =
      ((first :: rest).map fun t => classifyLane lane (pieces t)).foldr Lane.merge .empty := by
  simp [pieces, classifyLane_append, classifyOverlay]

theorem union_swap_preserves_lane (lane : Nat) (a b : Ty) (rest : List Ty) :
    classifyLane lane (pieces (.union a (b :: rest))) =
      classifyLane lane (pieces (.union b (a :: rest))) := by
  simp only [classifyUnion, List.map_cons, List.foldr_cons]
  cases classifyLane lane (pieces a) <;> cases classifyLane lane (pieces b) <;>
    cases (rest.map fun t => classifyLane lane (pieces t)).foldr Lane.merge .empty <;> rfl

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

theorem union_unaligned (first : Ty) (rest : List Ty) :
    hasUnaligned (.union first rest) =
      (hasUnaligned first || (overlay rest).any Piece.unaligned) := by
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

/-- An observation at the layout/classification boundary. Only the first
    two lanes can influence register transport in this fragment. Keep the
    total extent in eightbytes because MEMORY transport uses it. -/
structure ClassificationFacts where
  slots : Nat
  unaligned : Bool
  first : Lane
  second : Lane

def classificationFacts (t : Ty) : ClassificationFacts :=
  ⟨slotsFor t, hasUnaligned t, classifyLane 0 (pieces t), classifyLane 1 (pieces t)⟩

def ClassificationFacts.lower (f : ClassificationFacts) : Arg :=
  if 2 < f.slots || f.unaligned then .memory f.slots
  else
    let lanes := if f.slots = 0 then [] else if f.slots = 1 then [f.first] else [f.first, f.second]
    .classified f.slots (lanes.filterMap transportWord)

theorem lower_from_classificationFacts (t : Ty) : (classificationFacts t).lower = lower t := by
  unfold ClassificationFacts.lower classificationFacts lower hasUnaligned
  dsimp only
  cases h : slotsFor t with
  | zero => simp
  | succ k =>
    cases k with
    | zero => simp [show List.range 1 = [0] by decide, List.filterMap_cons]
    | succ k =>
      cases k with
      | zero => simp [show List.range 2 = [0, 1] by decide, List.filterMap_cons]
      | succ k =>
        have large : 2 < k + 1 + 1 + 1 := by omega
        simp [large]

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

theorem facts_preserve_signature (s : State) (left right : List Ty)
    (same : left.map classificationFacts = right.map classificationFacts) :
    allocateTypes s left = allocateTypes s right := by
  have lowered := congrArg (List.map ClassificationFacts.lower) same
  simp only [List.map_map, Function.comp_def, lower_from_classificationFacts] at lowered
  simp [allocateTypes, lowered]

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

def unionFixtures : List (String × Ty) :=
  [("overlay-sse", .union single [double]),
   ("overlay-integer", .union double [wide]),
   ("overlay-two-sse", .union (.record double [double]) [.array 2 single]),
   ("overlay-integer-sse", .union (.record wide [double]) [.array 1 double]),
   ("overlay-sse-integer", .union (.record double [wide]) [.array 1 double]),
   ("overlay-two-integers", .union (.record wide [double]) [.record double [wide]]),
   ("array-of-union", .record (.array 1 (.union single [integer])) []),
   ("shifted-union", .record integer [.union (.record single [integer]) [.record integer [single]]]),
   ("overlay-rounded", .union (.array 2 integer) [double]),
   ("nested-union", .union (.union single [integer]) [double]),
   ("overlay-memory", .union (.array 2 double) [byte]),
   ("overlay-large-memory", .union (.array 3 double) [byte])]

theorem equal_union_shape_insufficient :
    (layout (.union double [double])).size = (layout (.union double [wide])).size ∧
    (layout (.union double [double])).alignment = (layout (.union double [wide])).alignment ∧
    lower (.union double [double]) ≠ lower (.union double [wide]) := by decide

def sizedUnion (extra : Nat) : Ty := .union (.array (extra + 2) double) [byte]

theorem sized_union_slots (extra : Nat) : slotsFor (sizedUnion extra) = extra + 3 := by
  simp [sizedUnion, slotsFor, layout, memberLayouts, overlaySummary, effective,
    double, byte, width, alignUp, Nat.max_eq_right (show 1 ≤ 8 by decide),
    Nat.max_eq_right (show 1 ≤ (extra + 2 + 1) * 8 by omega)]
  omega

/-- Collapsing all MEMORY arguments would lose the final stack position.
    The number of eightbytes remains a parameter of the transport rule. -/
theorem sized_union_stack_distinguishes (s : State) (a b : Nat) (different : a ≠ b) :
    (SysvCallAllocation.step s (lower (sizedUnion a))).2 ≠
      (SysvCallAllocation.step s (lower (sizedUnion b))).2 := by
  rw [large_object_stack s _ (by rw [sized_union_slots]; omega),
    large_object_stack s _ (by rw [sized_union_slots]; omega)]
  intro equal
  have stacks := congrArg State.stack equal
  simp only [sized_union_slots] at stacks
  omega

def unionBasis : List (String × Ty) := unionFixtures.filter fun f =>
  f.1 ∈ ["overlay-sse", "overlay-integer", "overlay-two-sse", "overlay-integer-sse",
    "overlay-sse-integer", "overlay-two-integers", "overlay-memory", "overlay-large-memory"]

theorem union_basis_covers (f : String × Ty) (member : f ∈ unionFixtures) :
    fixtureKey f ∈ unionBasis.map fixtureKey := by
  have checked : unionFixtures.all (fun p => decide (fixtureKey p ∈ unionBasis.map fixtureKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem union_basis_count : unionBasis.length = 8 := by decide

theorem union_basis_minimum (selected : List (String × Ty))
    (covers : ∀ f ∈ unionFixtures, fixtureKey f ∈ selected.map fixtureKey) : 8 ≤ selected.length := by
  have unique : (unionBasis.map fixtureKey).Nodup := by decide
  have subset : unionBasis.map fixtureKey ⊆ selected.map fixtureKey := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, union_basis_count] using PackIndexing.required_length _ _ unique subset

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
  String.intercalate "," [name, toString s.size, toString s.alignment, transportLabel (classificationFacts t).lower,
    toString (slotsFor t)]


open SysvCallAllocation (registerEligible registers words allocate)

/-- Separate result register banks. A MEMORY result instead takes the
    caller's destination in RDI, and returns that same address in RAX. -/
def resultRegisters (arg : Arg) : Option (List Slot) :=
  if registerEligible arg then some (registers ⟨0, 0, 0⟩ (words arg)) else none

def resultEntry (arg : Arg) : State :=
  if registerEligible arg then ⟨0, 0, 0⟩ else ⟨1, 0, 0⟩

def signature (result : Ty) (args : List Ty) : Option (List Slot) × (List (List Slot) × State) :=
  (resultRegisters (lower result), allocateTypes (resultEntry (lower result)) args)

def signatureFromFacts (result : ClassificationFacts) (args : List ClassificationFacts) :
    Option (List Slot) × (List (List Slot) × State) :=
  (resultRegisters result.lower, allocate (resultEntry result.lower) (args.map ClassificationFacts.lower))

/-- The same classification projection covers the return route and the
    whole argument list, including register pressure from a hidden sret. -/
theorem signature_from_facts (result : Ty) (args : List Ty) :
    signatureFromFacts (classificationFacts result) (args.map classificationFacts) =
      signature result args := by
  simp [signatureFromFacts, signature, allocateTypes, List.map_map, Function.comp_def,
    lower_from_classificationFacts]

/-- In every finite named continuation, the hidden result pointer has
    exactly the placement effect of a leading INTEGER argument. -/
theorem memory_result_continuation (count : Nat) (args : List Arg) :
    allocate (resultEntry (.memory count)) args =
      ((allocate ⟨0, 0, 0⟩ (.int :: args)).1.drop 1,
       (allocate ⟨0, 0, 0⟩ (.int :: args)).2) := by rfl

theorem register_result_continuation (count : Nat) (payload : List Word) (args : List Arg) :
    allocate (resultEntry (.classified count payload)) args =
      allocate ⟨0, 0, 0⟩ args := by rfl

def resultRoutes : List (Option (List Slot)) :=
  [some [.gp 0], some [.sse 0], some [.gp 0, .gp 1], some [.gp 0, .sse 0],
   some [.sse 0, .gp 0], some [.sse 0, .sse 1], none]

/-- These are all routes for MEMORY or one or two classified eightbytes
    in the admitted INTEGER/SSE fragment. -/
theorem result_routes_complete (count : Nat) (payload : List Word)
    (nonempty : 0 < payload.length) (small : payload.length ≤ 2) :
    resultRegisters (.classified count payload) ∈ resultRoutes := by
  match payload with
  | [] => simp at nonempty
  | [a] =>
    cases a <;> simp only [resultRegisters, registerEligible, words, if_true] <;> decide
  | [a, b] =>
    cases a <;> cases b <;> simp only [resultRegisters, registerEligible, words, if_true] <;> decide
  | _ :: _ :: _ :: _ => simp only [List.length_cons] at small; omega

theorem memory_result_route (count : Nat) :
    resultRegisters (.memory count) ∈ resultRoutes := by
  change none ∈ resultRoutes
  decide

private theorem first_piece : (t : Ty) → ∃ p ∈ pieces t, p.offset = 0 ∧ 0 < p.size
  | .scalar leaf => by
    refine ⟨⟨0, width leaf, word leaf⟩, by simp [pieces], rfl, ?_⟩
    cases leaf <;> decide
  | .array n child => by
    obtain ⟨p, member, atStart, positive⟩ := first_piece child
    refine ⟨p, ?_, atStart, positive⟩
    apply List.mem_flatMap.mpr
    refine ⟨0, List.mem_range.mpr (by omega), List.mem_map.mpr ⟨p, member, ?_⟩⟩
    cases p
    simp [Piece.shift]
  | .record first rest => by
    obtain ⟨p, member, atStart, positive⟩ := first_piece first
    exact ⟨p, List.mem_append_left _ member, atStart, positive⟩
  | .packed first rest => by
    obtain ⟨p, member, atStart, positive⟩ := first_piece first
    exact ⟨p, List.mem_append_left _ member, atStart, positive⟩
  | .union first rest => by
    obtain ⟨p, member, atStart, positive⟩ := first_piece first
    exact ⟨p, List.mem_append_left _ member, atStart, positive⟩

private theorem first_lane_nonempty (t : Ty) : classifyLane 0 (pieces t) ≠ .empty := by
  obtain ⟨p, member, atStart, positive⟩ := first_piece t
  have hit : touches 0 p = true := by simp [touches, atStart, positive]
  unfold classifyLane
  cases kind : p.kind with
  | int =>
    have h : (pieces t).any (fun p => touches 0 p && p.kind == .int) = true :=
      List.any_eq_true.mpr ⟨p, member, by simp [hit, kind]⟩
    simp [h]
  | fp =>
    have h : (pieces t).any (fun p => touches 0 p && p.kind == .fp) = true :=
      List.any_eq_true.mpr ⟨p, member, by simp [hit, kind]⟩
    split <;> simp [h]

/-- Every recursive type in the model lowers to one of the seven routes. -/
theorem classified_result_routes (t : Ty) : resultRegisters (lower t) ∈ resultRoutes := by
  by_cases large : 2 < slotsFor t
  · simpa only [lower, if_pos large] using memory_result_route (slotsFor t)
  by_cases unaligned : (pieces t).any Piece.unaligned = true
  · simpa only [lower, if_neg large, unaligned, if_true] using memory_result_route (slotsFor t)
  let laneWord := fun lane => transportWord (classifyLane lane (pieces t))
  let payload := (List.range (slotsFor t)).filterMap laneWord
  have positive : 0 < slotsFor t := by
    have size := (layout t).size_pos
    unfold slotsFor
    omega
  have first : ∃ w, laneWord 0 = some w := by
    cases h : classifyLane 0 (pieces t) with
    | empty => exact False.elim (first_lane_nonempty t h)
    | sse => exact ⟨.fp, by simp [laneWord, h, transportWord]⟩
    | integer => exact ⟨.int, by simp [laneWord, h, transportWord]⟩
  obtain ⟨w, atZero⟩ := first
  have member : w ∈ payload := List.mem_filterMap.mpr ⟨0, List.mem_range.mpr positive, atZero⟩
  have nonempty : 0 < payload.length := by
    suffices payload.length ≠ 0 by omega
    intro zero
    have empty : payload = [] := by
      cases shape : payload with
      | nil => rfl
      | cons => simp [shape] at zero
    simp [empty] at member
  have sizeBound : payload.length ≤ slotsFor t := by
    simpa only [List.length_range] using List.length_filterMap_le laneWord (List.range (slotsFor t))
  simpa only [lower, if_neg large, Bool.eq_false_iff.mpr unaligned, if_false] using
    result_routes_complete (slotsFor t) payload nonempty (by omega)

def returnFixtures : List (String × Ty) :=
  fixtures ++ packedFixtures ++ [("single-float", .record single [])]

def returnBasis : List (String × Ty) := returnFixtures.filter fun f =>
  f.1 ∈ ["integer-dominates-float", "single-float", "integer-array", "integer-double",
    "double-integer", "float-array", "three-eightbytes"]

def returnKey (f : String × Ty) : Option (List Slot) := resultRegisters (fixtureKey f)

def unionReturnBasis : List (String × Ty) :=
  unionBasis.filter fun f => f.1 != "overlay-large-memory"

theorem union_return_basis_count : unionReturnBasis.length = 7 := by decide

/-- The union witnesses realize every result route of the entire recursive fragment. -/
theorem union_return_basis_covers (t : Ty) :
    resultRegisters (lower t) ∈ unionReturnBasis.map returnKey := by
  have checked : resultRoutes.all (fun route => decide (route ∈ unionReturnBasis.map returnKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked _ (classified_result_routes t))

theorem union_return_basis_minimum (selected : List (String × Ty))
    (covers : ∀ t, resultRegisters (lower t) ∈ selected.map returnKey) : 7 ≤ selected.length := by
  have unique : (unionReturnBasis.map returnKey).Nodup := by decide
  have subset : unionReturnBasis.map returnKey ⊆ selected.map returnKey := by
    intro key member
    obtain ⟨f, _, rfl⟩ := List.mem_map.mp member
    exact covers f.2
  simpa only [List.length_map, union_return_basis_count] using
    PackIndexing.required_length _ _ unique subset

theorem return_basis_covers (f : String × Ty) (member : f ∈ returnFixtures) :
    returnKey f ∈ returnBasis.map returnKey := by
  have checked : returnFixtures.all (fun p => decide (returnKey p ∈ returnBasis.map returnKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked f member)

theorem return_basis_count : returnBasis.length = 7 := by decide

theorem return_basis_exhausts_routes (route : Option (List Slot)) (member : route ∈ resultRoutes) :
    route ∈ returnBasis.map returnKey := by
  have checked : resultRoutes.all (fun p => decide (p ∈ returnBasis.map returnKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked route member)

theorem return_basis_minimum (selected : List (String × Ty))
    (covers : ∀ f ∈ returnFixtures, returnKey f ∈ selected.map returnKey) : 7 ≤ selected.length := by
  have unique : (returnBasis.map returnKey).Nodup := by decide
  have subset : returnBasis.map returnKey ⊆ selected.map returnKey := by
    intro k member
    obtain ⟨f, hf, rfl⟩ := List.mem_map.mp member
    exact covers f (List.mem_filter.mp hf).1
  simpa only [List.length_map, return_basis_count] using PackIndexing.required_length _ _ unique subset

def resultLabel : Slot → String
  | .gp 0 => "rax"
  | .gp _ => "rdx"
  | .sse i => "xmm" ++ toString i
  | .stack i => "stack" ++ toString i

def returnCsvRow (name : String) (t : Ty) : String :=
  let arg := (classificationFacts t).lower
  let route := match resultRegisters arg with
    | none => "rdi->rax"
    | some slots => String.intercalate "+" (slots.map resultLabel)
  let inputs := (allocate (resultEntry arg) (List.replicate 6 .int ++ [.fp])).1
  String.intercalate "," [name, route, String.intercalate "+" (inputs.flatMap (List.map SysvCallAllocation.slotLabel))]

end AbiLean.SysvAggregateClassification
