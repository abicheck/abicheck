import AbiLean.ApiBasis.Layout.Record
import AbiLean.SysvAggregateClassification

/- Default SysV LP64 flat records of ordinary scalars, named unsigned bit-fields
   and unnamed zero-width barriers. No packing or explicit over-alignment. -/
namespace AbiLean.SysvBitFieldTransport

open AbiLean.ApiBasis.Record
open AbiLean.Layout (alignUp)
open AbiLean.SysvCallAllocation (Arg Word State Slot)
open AbiLean.SysvAggregateClassification (Scalar)

inductive Base
  | byte | half | int | wide

def Base.bytes : Base → Nat
  | .byte => 1 | .half => 2 | .int => 4 | .wide => 8

inductive Field
  | scalar (kind : Scalar)
  | bits (base : Base) (widthMinusOne : Fin (8 * base.bytes))
  | barrier (base : Base)

def Field.member : Field → Member
  | .scalar s =>
    let size := SysvAggregateClassification.width s
    let rep := match SysvAggregateClassification.word s with
      | .int => Rep.unsigned
      | .fp => Rep.float
    { name := "", rep, size, align := size }
  | .bits b w => { name := "", rep := .unsigned, size := b.bytes, bits := some (w.val + 1) }
  | .barrier b => { name := "", rep := .unsigned, size := b.bytes, bits := some 0 }

def declaration (fields : List Field) : Decl := { members := fields.map Field.member }

private theorem align_shift (position count unit : Nat) (positive : 0 < unit) :
    alignUp (position + count * unit) unit = alignUp position unit + count * unit := by
  unfold alignUp
  have shift : position + count * unit + unit - 1 = position + unit - 1 + unit * count := by
    rw [Nat.mul_comm unit count]
    omega
  rw [shift, Nat.add_mul_div_left _ _ positive, Nat.add_mul]

/-- The intra-eightbyte phase determines whether a field crosses its base unit.
    Whole eightbytes translate the resulting field position. -/
theorem field_start_shift (field : Field) (position count : Nat) :
    field.member.start false (position + count * 64) =
      field.member.start false position + count * 64 := by
  cases field with
  | scalar s =>
    cases s <;> simp [Field.member, Member.start, SysvAggregateClassification.width] <;>
      first
      | exact align_shift position count 64 (by decide)
      | simpa [Nat.mul_assoc] using align_shift position (count * 2) 32 (by decide)
      | simpa [Nat.mul_assoc] using align_shift position (count * 4) 16 (by decide)
      | simpa [Nat.mul_assoc] using align_shift position (count * 8) 8 (by decide)
  | barrier b =>
    cases b <;> simp [Field.member, Base.bytes, Member.start] <;>
      first
      | exact align_shift position count 64 (by decide)
      | simpa [Nat.mul_assoc] using align_shift position (count * 2) 32 (by decide)
      | simpa [Nat.mul_assoc] using align_shift position (count * 4) 16 (by decide)
      | simpa [Nat.mul_assoc] using align_shift position (count * 8) 8 (by decide)
  | bits b w =>
    have crossing (unit factor : Nat) (positive : 0 < unit) (scale : factor * unit = 64)
        (width : Nat) (nonzero : 0 < width) :
        (if (position + count * 64) / unit = (position + count * 64 + width - 1) / unit
          then position + count * 64 else alignUp (position + count * 64) unit) =
        (if position / unit = (position + width - 1) / unit
          then position else alignUp position unit) + count * 64 := by
      have times : count * 64 = count * factor * unit := by rw [Nat.mul_assoc, scale]
      have first : (position + count * 64) / unit = position / unit + count * factor := by
        rw [times, Nat.mul_comm (count * factor), Nat.add_mul_div_left _ _ positive]
      have last : (position + count * 64 + width - 1) / unit =
          (position + width - 1) / unit + count * factor := by
        have offset : position + count * 64 + width - 1 =
            (position + width - 1) + unit * (count * factor) := by
          rw [Nat.mul_comm unit, ← times]
          omega
        rw [offset, Nat.add_mul_div_left _ _ positive]
      have aligned := align_shift position (count * factor) unit positive
      rw [← times] at aligned
      simp [first, last, aligned]
      split <;> rfl
    cases b <;> simp [Field.member, Base.bytes, Member.start] <;>
      first
      | exact crossing 8 8 (by decide) rfl _ (by omega)
      | exact crossing 16 4 (by decide) rfl _ (by omega)
      | exact crossing 32 2 (by decide) rfl _ (by omega)
      | exact crossing 64 1 (by decide) rfl _ (by omega)

theorem record_positions_shift (fields : List Field) (position count : Nat) :
    placeFrom false (position + count * 64) (fields.map Field.member) =
      (placeFrom false position (fields.map Field.member)).map (fun (m, p) => (m, p + count * 64)) := by
  induction fields generalizing position with
  | nil => rfl
  | cons f rest ih =>
    simp only [List.map_cons, placeFrom, field_start_shift]
    rw [show f.member.start false position + count * 64 + f.member.width =
      (f.member.start false position + f.member.width) + count * 64 by omega, ih]

theorem field_start_phase (field : Field) (position : Nat) :
    field.member.start false position =
      field.member.start false (position % 64) + position / 64 * 64 := by
  have split : position = position % 64 + position / 64 * 64 := by omega
  conv => lhs; rw [split]
  exact field_start_shift _ _ _

private theorem aligned_within_unit (pos unit width : Nat) (positive : 0 < unit)
    (fits : width ≤ unit) (nonzero : 0 < width) :
    alignUp pos unit / unit = (alignUp pos unit + width - 1) / unit := by
  unfold alignUp
  let n := (pos + unit - 1) / unit
  change n * unit / unit = (n * unit + width - 1) / unit
  have split : n * unit + width - 1 = (width - 1) + unit * n := by
    rw [Nat.mul_comm unit n]
    omega
  rw [split, Nat.add_mul_div_left _ _ positive, Nat.div_eq_of_lt (show width - 1 < unit by omega),
    Nat.zero_add, Nat.mul_div_cancel _ positive]

/-- Each nonempty naturally placed member occupies a single eightbyte.
    A bit-field crossed by a storage-unit boundary starts at the next unit. -/
theorem field_within_eightbyte (f : Field) (pos : Nat) (nonzero : 0 < f.member.width) :
    f.member.start false pos / 64 =
      (f.member.start false pos + f.member.width - 1) / 64 := by
  have through_unit (start width unit factor : Nat) (scale : unit * factor = 64)
      (same : start / unit = (start + width - 1) / unit) :
      start / 64 = (start + width - 1) / 64 := by
    simpa only [Nat.div_div_eq_div_mul, scale] using congrArg (fun n => n / factor) same
  cases f with
  | barrier b => simp [Field.member, Member.width, Nat.not_lt_zero] at nonzero
  | scalar s =>
    have aligned (unit factor : Nat) (positive : 0 < unit) (scale : unit * factor = 64) :
        alignUp pos unit / 64 = (alignUp pos unit + unit - 1) / 64 :=
      through_unit _ unit unit factor scale (aligned_within_unit pos unit unit positive (by omega) positive)
    cases s
    case u8 => exact aligned 8 8 (by decide) rfl
    case u16 => exact aligned 16 4 (by decide) rfl
    case u32 => exact aligned 32 2 (by decide) rfl
    case u64 => exact aligned 64 1 (by decide) rfl
    case f32 => exact aligned 32 2 (by decide) rfl
    case f64 => exact aligned 64 1 (by decide) rfl
  | bits b w =>
    have placement (unit factor width : Nat) (positive : 0 < unit) (scale : unit * factor = 64)
        (fits : width ≤ unit) (nz : 0 < width) :
        let start := if pos / unit = (pos + width - 1) / unit then pos else alignUp pos unit
        start / 64 = (start + width - 1) / 64 := by
      dsimp
      split
      · exact through_unit _ _ unit factor scale (by assumption)
      · exact through_unit _ _ unit factor scale (aligned_within_unit _ _ _ positive fits nz)
    have bound := Nat.succ_le_of_lt w.isLt
    have nz : 0 < w.val + 1 := by omega
    cases b <;> simp only [Field.member, Base.bytes, Member.start, Member.width, Option.getD_some,
      Bool.false_or, decide_eq_true_eq]
    case byte => exact placement 8 8 (w.val + 1) (by decide) rfl bound nz
    case half => exact placement 16 4 (w.val + 1) (by decide) rfl bound nz
    case int => exact placement 32 2 (w.val + 1) (by decide) rfl bound nz
    case wide => exact placement 64 1 (w.val + 1) (by decide) rfl bound nz

def laneWord (lane : Nat) (placed : List (Member × Nat)) : Option Word :=
  let touches := fun (m, bit) =>
    if m.width = 0 then false
    else decide (bit < 64 * (lane + 1) ∧ 64 * lane < bit + m.width)
  if placed.any (fun p => touches p && decide (p.1.rep ≠ .float)) then some .int
  else if placed.any (fun p => touches p && decide (p.1.rep = .float)) then some .fp
  else none

theorem barrier_adds_no_class (lane bit : Nat) (base : Base) (rest : List (Member × Nat)) :
    laneWord lane ((Field.member (.barrier base), bit) :: rest) = laneWord lane rest := by
  simp [laneWord, Field.member, Member.width, Bool.false_and, Bool.false_or]
  rfl

def lower (fields : List Field) : Arg :=
  let record := declaration fields
  let slots := (record.size + 7) / 8
  if 2 < slots then .memory slots
  else .classified slots ((List.range slots).filterMap (fun lane => laneWord lane record.places))

theorem same_transport_replaces (left right : List Field) (same : lower left = lower right)
    (state : State) (before after : List Arg) :
    SysvCallAllocation.allocate state (before ++ lower left :: after) =
      SysvCallAllocation.allocate state (before ++ lower right :: after) := by rw [same]

def bits (base : Base) (width : Nat) (valid : 0 < width ∧ width ≤ 8 * base.bytes := by decide) :
    Field :=
  .bits base ⟨width - 1, by have := valid.1; have := valid.2; omega⟩

def oldWidth : List Field := [bits .int 7, bits .int 5]
def newWidth : List Field := [bits .int 8, bits .int 5]

theorem same_transport_moved_field :
    (declaration oldWidth).size = (declaration newWidth).size ∧
    (declaration oldWidth).align = (declaration newWidth).align ∧
    lower oldWidth = lower newWidth ∧
    ((declaration oldWidth).places.map Prod.snd)[1]? ≠
      ((declaration newWidth).places.map Prod.snd)[1]? := by decide

def fixtures : List (String × List Field) :=
  [("same-word", oldWidth),
   ("width-edit", newWidth),
   ("mixed-base", [bits .byte 7, bits .half 10]),
   ("next-integer-lane", [bits .wide 61, bits .int 6]),
   ("integer-float", [bits .int 5, .scalar .f32]),
   ("integer-sse", [bits .int 5, .scalar .f64]),
   ("sse-integer", [.scalar .f64, bits .int 5]),
   ("barrier-tail", [.scalar .f32, .barrier .wide]),
   ("barrier-middle", [.scalar .f32, .barrier .wide, .scalar .f32]),
   ("stack-three", [bits .int 5, .scalar .f64, .scalar .f64]),
   ("stack-four", [bits .int 5, .scalar .f64, .scalar .f64, .scalar .f64])]

def key (row : String × List Field) : Arg := lower row.2

def basis : List (String × List Field) := fixtures.filter fun row =>
  row.1 ∉ ["width-edit", "mixed-base", "integer-float"]

theorem basis_count : basis.length = 8 := by decide

theorem basis_covers (row : String × List Field) (member : row ∈ fixtures) :
    key row ∈ basis.map key := by
  have checked : fixtures.all (fun p => decide (key p ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked row member)

theorem basis_minimum (schedule : List (String × List Field))
    (covers : ∀ row ∈ fixtures, key row ∈ schedule.map key) : 8 ≤ schedule.length := by
  have unique : (basis.map key).Nodup := by decide
  have subset : basis.map key ⊆ schedule.map key := by
    intro arg member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp selected).1
  simpa only [basis_count, List.length_map] using PackIndexing.required_length _ _ unique subset

def entrySlots (row : String × List Field) : List Slot :=
  (SysvCallAllocation.step ⟨0, 0, 0⟩ (key row)).1

/-- These representatives differ even in the observed slots of an empty call. -/
theorem observed_argument_minimum (schedule : List (String × List Field))
    (covers : ∀ row ∈ fixtures, entrySlots row ∈ schedule.map entrySlots) :
    8 ≤ schedule.length := by
  have unique : (basis.map entrySlots).Nodup := by decide
  have subset : basis.map entrySlots ⊆ schedule.map entrySlots := by
    intro route member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp selected).1
  simpa only [basis_count, List.length_map] using PackIndexing.required_length _ _ unique subset

def resultKey (row : String × List Field) : Option (List Slot) :=
  SysvAggregateClassification.resultRegisters (key row)

def resultBasis : List (String × List Field) := basis.filter fun row => row.1 != "stack-four"

theorem result_basis_count : resultBasis.length = 7 := by decide

theorem result_basis_covers (route : Option (List Slot))
    (member : route ∈ SysvAggregateClassification.resultRoutes) :
    route ∈ resultBasis.map resultKey := by
  have checked : SysvAggregateClassification.resultRoutes.all
      (fun p => decide (p ∈ resultBasis.map resultKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked route member)

theorem result_basis_minimum (schedule : List (String × List Field))
    (covers : ∀ row ∈ fixtures, resultKey row ∈ schedule.map resultKey) :
    7 ≤ schedule.length := by
  have unique : (resultBasis.map resultKey).Nodup := by decide
  have subset : resultBasis.map resultKey ⊆ schedule.map resultKey := by
    intro route member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp (List.mem_filter.mp selected).1).1
  simpa only [result_basis_count, List.length_map] using
    PackIndexing.required_length _ _ unique subset

def layoutCsvRow (name : String) (record : Decl) (leaves : List (Member × Nat)) (arg : Arg) :
    String :=
  let label := if SysvCallAllocation.registerEligible arg then
    String.mk ((SysvCallAllocation.words arg).map fun w => if w = .int then 'i' else 's')
    else "memory"
  let positions := "+".intercalate (leaves.map fun (m, start) =>
    toString start ++ ":" ++ toString m.width)
  ",".intercalate [name, toString record.size, toString record.align, label,
    toString (SysvCallAllocation.stackSlots arg), positions]

def csvRow (name : String) (fields : List Field) : String :=
  let record := declaration fields
  layoutCsvRow name record record.places (lower fields)

end AbiLean.SysvBitFieldTransport
