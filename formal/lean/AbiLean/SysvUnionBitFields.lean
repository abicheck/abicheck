import AbiLean.SysvBitFieldTransport
import AbiLean.SysvUnnamedBitFields

/- Natural unions containing a double at offset zero and, optionally,
   an unsigned-long bit-field. The zero-width case is compiler-specific. -/
namespace AbiLean.SysvUnionBitFields

open AbiLean.ApiBasis.Record
open AbiLean.SysvBitFieldTransport (Field laneWord)
open AbiLean.SysvUnnamedBitFields (Compiler Carrier label)

inductive Alternative
  | absent | barrier | named (widthMinusOne : Fin 64)
  deriving DecidableEq

def member : Alternative → List Member
  | .absent => []
  | .barrier => [(Field.barrier .wide).member]
  | .named w => [(Field.bits .wide w).member]

def declaration (alt : Alternative) : Decl :=
  { key := .union, members := (Field.scalar .f64).member :: member alt }

theorem overlay_at_zero (alt : Alternative) :
    ∀ p ∈ (declaration alt).places, p.2 = 0 := by
  intro p h
  obtain ⟨_, _, rfl⟩ := List.mem_map.mp h
  rfl

theorem same_shape (alt : Alternative) :
    (declaration alt).size = 8 ∧ (declaration alt).align = 8 := by
  cases alt with
  | absent => decide
  | barrier => decide
  | named w =>
    have width : w.val + 1 ≤ 64 := Nat.succ_le_of_lt w.isLt
    simp [declaration, member, Decl.size, Decl.align, Field.member,
      SysvAggregateClassification.width, Member.width, SysvBitFieldTransport.Base.bytes,
      Nat.max_eq_left width, AbiLean.Layout.alignUp] <;> decide

theorem named_overlays_integer (w : Fin 64) :
    laneWord 0 (declaration (.named w)).places = some .int := by
  simp [laneWord, declaration, member, Decl.places, Field.member, Member.width,
    SysvAggregateClassification.width, SysvAggregateClassification.word,
    SysvBitFieldTransport.Base.bytes, Nat.not_lt_zero]

def carrier : Compiler → Alternative → Carrier
  | _, .named _ | .gcc, .barrier => .integer
  | _, _ => .sse

def signature (a : Alternative) := (carrier .gcc a, carrier .clang a)
def basis : List Alternative := [.absent, .barrier, .named 0]
def probes : List Alternative := basis ++ [.named 4, .named 31, .named 63]

theorem basis_covers (alt : Alternative) : signature alt ∈ basis.map signature := by
  cases alt with
  | absent => decide
  | barrier => decide
  | named _ =>
    change signature (.named 0) ∈ basis.map signature
    decide

theorem basis_minimum (schedule : List Alternative)
    (covers : ∀ alt, signature alt ∈ schedule.map signature) : 3 ≤ schedule.length := by
  have unique : (basis.map signature).Nodup := by decide
  have subset : basis.map signature ⊆ schedule.map signature := by
    intro k member
    obtain ⟨alt, _, rfl⟩ := List.mem_map.mp member
    exact covers alt
  simpa [basis] using PackIndexing.required_length _ _ unique subset

theorem same_header_different_carrier :
    carrier .gcc .barrier ≠ carrier .clang .barrier := by decide

def key : Alternative → String
  | .absent => "absent" | .barrier => "0" | .named w => toString (w.val + 1)

def csvRow (alt : Alternative) : String :=
  let decl := declaration alt
  ",".intercalate [key alt, toString decl.size, toString decl.align,
    label (carrier .gcc alt), label (carrier .clang alt)]

end AbiLean.SysvUnionBitFields
