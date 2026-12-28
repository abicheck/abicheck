import AbiLean.SysvBitFieldTransport

/- Flat GNU full-record packed records on SysV LP64. Named unsigned bit-fields
   can span an eightbyte. Ordinary scalars still require natural alignment
   for register transport. Zero-width barriers retain their base alignment. -/
namespace AbiLean.SysvPackedBitFields

open AbiLean.ApiBasis.Record
open AbiLean.SysvBitFieldTransport (Base Field bits laneWord layoutCsvRow)
open AbiLean.SysvCallAllocation (Arg State)

def declaration (fields : List Field) : Decl :=
  { members := fields.map Field.member, packed := true }

def unalignedScalar (placed : Member × Nat) : Bool :=
  placed.1.bits.isNone && decide (placed.2 % (8 * placed.1.align) ≠ 0)

def lower (fields : List Field) : Arg :=
  let record := declaration fields
  let slots := (record.size + 7) / 8
  if 2 < slots ∨ record.places.any unalignedScalar = true then .memory slots
  else .classified slots ((List.range slots).filterMap fun lane => laneWord lane record.places)

theorem packed_bit_starts_at_cursor (base : Base) (width : Fin (8 * base.bytes))
    (cursor : Nat) : (Field.bits base width).member.start true cursor = cursor := rfl

theorem packed_barrier_aligns (base : Base) (cursor : Nat) :
    (Field.barrier base).member.start true cursor =
      AbiLean.Layout.alignUp cursor (8 * base.bytes) := rfl

theorem unaligned_scalar_spills (fields : List Field) (s : State)
    (bad : (declaration fields).places.any unalignedScalar = true) :
    (SysvCallAllocation.step s (lower fields)).2 =
      { s with stack := s.stack + ((declaration fields).size + 7) / 8 } := by
  simp [lower, bad, SysvCallAllocation.step, SysvCallAllocation.fits,
    SysvCallAllocation.registerEligible, SysvCallAllocation.stackSlots]

theorem crossing_integer_field_hits_both (base : Base) (width : Fin (8 * base.bytes))
    (lane start : Nat) (before : start < 64 * (lane + 1))
    (after : 64 * (lane + 1) < start + (Field.bits base width).member.width)
    (rest : List (Member × Nat)) :
    laneWord lane (((Field.bits base width).member, start) :: rest) = some .int ∧
    laneWord (lane + 1) (((Field.bits base width).member, start) :: rest) = some .int := by
  let member := (Field.bits base width).member
  change 64 * (lane + 1) < start + member.width at after
  have nz : member.width ≠ 0 := by simp [member, Field.member, Member.width]
  have integer : member.rep ≠ .float := by simp [member, Field.member]
  have hit (n : Nat) (inside : start < 64 * (n + 1) ∧ 64 * n < start + member.width) :
      laneWord n ((member, start) :: rest) = some .int := by
    have flag : (if member.width = 0 then false
        else decide (start < 64 * (n + 1) ∧ 64 * n < start + member.width)) = true := by
      simp [nz, inside]
    simp [laneWord, List.any_cons, flag, integer, nz, inside]
  exact ⟨hit lane ⟨before, by omega⟩, hit (lane + 1) ⟨by omega, after⟩⟩

def single : Field := .scalar .f32
def double : Field := .scalar .f64
def narrow : Field := bits .int 5
def full : Field := bits .wide 64
def barrier : Field := .barrier .wide

def aligned : List Field := [bits .wide 31, single, bits .int 3, barrier]
def unaligned : List Field := [bits .wide 33, single, bits .int 3, barrier]

theorem equal_extent_different_transport :
    (declaration aligned).size = (declaration unaligned).size ∧
    (declaration aligned).align = (declaration unaligned).align ∧
    lower aligned = .classified 2 [.int, .int] ∧ lower unaligned = .memory 2 := by decide

def fixtures : List (String × List Field) :=
  [("mixed-units", [bits .byte 7, bits .half 10]),
   ("cross-eightbytes", [bits .wide 61, bits .int 6]),
   ("integer-float", [single, narrow]),
   ("aligned-integer-sse", [full, double]),
   ("sse-integer", [double, narrow]),
   ("barrier-tail", [single, barrier]),
   ("barrier-middle", [single, barrier, single]),
   ("unaligned-float", [narrow, single]),
   ("unaligned-double", [narrow, double]),
   ("stack-three", [full, double, double]),
   ("stack-four", [full, double, double, double]),
   ("aligned-edit", aligned),
   ("unaligned-edit", unaligned)]

def key (row : String × List Field) : Arg := lower row.2
def observed (row : String × List Field) := (SysvCallAllocation.step ⟨0, 0, 0⟩ (key row)).1
def resultKey (row : String × List Field) :=
  SysvAggregateClassification.resultRegisters (key row)

def basis : List (String × List Field) := fixtures.filter fun row =>
  row.1 ∉ ["integer-float", "aligned-edit", "unaligned-edit"]

def resultBasis : List (String × List Field) := basis.filter fun row =>
  row.1 ∉ ["unaligned-double", "stack-three", "stack-four"]

theorem basis_count : basis.length = 10 := by decide
theorem result_basis_count : resultBasis.length = 7 := by decide

theorem basis_covers (row : String × List Field) (member : row ∈ fixtures) :
    key row ∈ basis.map key := by
  have checked : fixtures.all (fun r => decide (key r ∈ basis.map key)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked row member)

theorem basis_in_call_context (row : String × List Field) (member : row ∈ fixtures)
    (state : State) (before after : List Arg) :
    ∃ representative ∈ basis,
      SysvCallAllocation.allocate state (before ++ key row :: after) =
      SysvCallAllocation.allocate state (before ++ key representative :: after) := by
  obtain ⟨r, selected, same⟩ := List.mem_map.mp (basis_covers row member)
  exact ⟨r, selected, by rw [same]⟩

theorem result_basis_covers (row : String × List Field) (member : row ∈ fixtures) :
    resultKey row ∈ resultBasis.map resultKey := by
  have checked : fixtures.all (fun r => decide (resultKey r ∈ resultBasis.map resultKey)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp checked row member)

theorem argument_minimum (schedule : List (String × List Field))
    (covers : ∀ row ∈ fixtures, observed row ∈ schedule.map observed) : 10 ≤ schedule.length := by
  have unique : (basis.map observed).Nodup := by decide
  have subset : basis.map observed ⊆ schedule.map observed := by
    intro route member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp selected).1
  simpa only [basis_count, List.length_map] using PackIndexing.required_length _ _ unique subset

theorem result_minimum (schedule : List (String × List Field))
    (covers : ∀ row ∈ fixtures, resultKey row ∈ schedule.map resultKey) : 7 ≤ schedule.length := by
  have unique : (resultBasis.map resultKey).Nodup := by decide
  have subset : resultBasis.map resultKey ⊆ schedule.map resultKey := by
    intro route member
    obtain ⟨row, selected, rfl⟩ := List.mem_map.mp member
    exact covers row (List.mem_filter.mp (List.mem_filter.mp selected).1).1
  simpa only [result_basis_count, List.length_map] using PackIndexing.required_length _ _ unique subset

def csvRow (name : String) (fields : List Field) : String :=
  let record := declaration fields
  layoutCsvRow name record record.places (lower fields)

end AbiLean.SysvPackedBitFields
