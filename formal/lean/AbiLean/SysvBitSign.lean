/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvSignedBitFields
import AbiLean.HiddenContracts

/- AMD64 LP64, C17, two's-complement signed int. The public named field
   has an explicit sign, identical width and identical bit position. No
   out-of-range assignment is needed. Width 32 is excluded because an
   unsigned 32-bit value need not promote to int. -/
namespace AbiLean.SysvBitSign

open SysvSignedBitFields (signBit decode decodeWindow decode_window_splice transport)
open ApiBasis.Record (Decl)
open HiddenContracts (Exact)

abbrev Width := Fin 31
def width (w : Width) := w.val + 1

theorem width_range (w : Width) : 1 ≤ width w ∧ width w ≤ 31 := by
  unfold width
  omega

theorem widths_cover (n : Nat) (lo : 1 ≤ n) (hi : n ≤ 31) :
    ∃ w : Width, width w = n := by
  exact ⟨⟨n-1, by omega⟩, Nat.sub_add_cancel lo⟩

private theorem twice (w : Width) : 2 ^ width w = signBit (width w) * 2 := by
  simp [width, signBit, Nat.pow_succ]

/-- The mathematical input domain of the field, before integer promotion. -/
def fits (w : Width) (signed : Bool) (v : Int) : Prop :=
  if signed then
    -Int.ofNat (signBit (width w)) ≤ v ∧ v < Int.ofNat (signBit (width w))
  else 0 ≤ v ∧ v < Int.ofNat (2 ^ width w)

def encode (w : Width) (v : Int) : Nat :=
  if v < 0 then (v + Int.ofNat (2 ^ width w)).toNat else v.toNat

theorem assignment (w : Width) (s : Bool) (v : Int) (valid : fits w s v) :
    encode w v < 2 ^ width w ∧ decode (width w) s (encode w v) = v := by
  have h := twice w
  cases s <;> simp [fits, encode, decode] at valid ⊢ <;>
    split <;> try omega
  all_goals split <;> omega

theorem readable (w : Width) (s : Bool) (raw : Nat) (valid : raw < 2 ^ width w) :
    fits w s (decode (width w) s raw) ∧ encode w (decode (width w) s raw) = raw := by
  have h := twice w
  cases s <;> simp [fits, encode, decode] <;> repeat' first | omega | split

theorem promotes_to_int (w : Width) (s : Bool) (v : Int) (valid : fits w s v) :
    -2147483648 ≤ v ∧ v ≤ 2147483647 := by
  have bound : (2 : Nat) ^ width w ≤ 2147483648 :=
    Nat.pow_le_pow_of_le_right Nat.zero_lt_two (width_range w).2
  have h := twice w
  cases s <;> simp [fits] at valid <;> omega

theorem common_values (w : Width) (v : Int) :
    fits w true v ∧ fits w false v ↔ 0 ≤ v ∧ v < Int.ofNat (signBit (width w)) := by
  have h := twice w
  simp [fits]
  omega

/-- In particular, an old client using only common values cannot expose
    the change by testing that the field comes back as written. -/
theorem common_round_trip (w : Width) (v : Int)
    (valid : fits w true v ∧ fits w false v) (s : Bool) :
    decode (width w) s (encode w v) = v := by
  cases s
  · exact (assignment _ _ _ valid.2).2
  · exact (assignment _ _ _ valid.1).2

/-- The old client encodes a value valid under its declaration. The
    provider reads that very window. All other bits are arbitrary. -/
def receive (w : Width) (s : Bool) (start low high : Nat) (v : Int) : Int :=
  decodeWindow start (width w) s (low + 2 ^ start * (encode w v + 2 ^ width w * high))

theorem payload_only (w : Width) (old provider : Bool) (start low high : Nat)
    (lowFits : low < 2 ^ start) (v : Int) (valid : fits w old v) :
    receive w provider start low high v = decode (width w) provider (encode w v) :=
  decode_window_splice _ _ _ _ _ _ lowFits (assignment _ _ _ valid).1

/-- For every legal old assignment, a sign change is observable by this
    reader exactly when the bit at the top of the field is set. -/
theorem read_change_iff (w : Width) (old provider : Bool) (start low high : Nat)
    (lowFits : low < 2 ^ start) (v : Int) (valid : fits w old v) :
    receive w provider start low high v ≠ v ↔
      old ≠ provider ∧ SysvSignedBitFields.changed (width w) (encode w v) = true := by
  rw [payload_only _ _ _ _ _ _ lowFits _ valid]
  have h := (assignment _ _ _ valid).2
  have bit := SysvSignedBitFields.sign_decides_value_change (width w) (encode w v)
  cases old <;> cases provider <;> simp [h] at bit ⊢
  · exact bit
  · exact ne_comm.trans bit

def probe (w : Width) (old : Bool) := decode (width w) old (2 ^ width w - 1)

theorem probe_values (w : Width) :
    probe w true = -1 ∧ probe w false = Int.ofNat (2 ^ width w - 1) := by
  have h := twice w
  have pos : 0 < signBit (width w) := Nat.pow_pos Nat.zero_lt_two
  have high : signBit (width w) ≤ 2 ^ width w - 1 := by omega
  simp [probe, decode, high]
  omega

theorem old_client (w : Width) (old new : Bool) (start low high : Nat)
    (lowFits : low < 2 ^ start) :
    fits w old (probe w old) ∧
    receive w old start low high (probe w old) = probe w old ∧
    (receive w new start low high (probe w old) ≠ probe w old ↔ old ≠ new) := by
  have nz : 0 < (2 : Nat) ^ width w := Nat.pow_pos Nat.zero_lt_two
  obtain ⟨valid, bits⟩ := readable w old (2 ^ width w - 1) (by omega)
  change fits w old (probe w old) at valid
  change encode w (probe w old) = _ at bits
  refine ⟨valid, ?_, ?_⟩
  · rw [payload_only w old old _ _ _ lowFits _ valid, bits]; rfl
  · rw [payload_only w old new _ _ _ lowFits _ valid, bits]
    change probe w new ≠ probe w old ↔ old ≠ new
    obtain ⟨a,b⟩ := probe_values w
    cases old <;> cases new <;> simp [a,b] <;> omega

/-- The machine statement concerns the natural one-field struct only.
    The window lemmas above require no assumption about neighboring bits. -/
def declaration (w : Width) (s : Bool) : Decl :=
  { members := [{ name := "value", rep := if s then .signed else .unsigned,
                  size := 4, bits := some (width w) }] }

theorem same_machine_transport :
    ∀ (w : Width) (s : Bool),
    let d := declaration w s
    d.size = 4 ∧ d.align = 4 ∧ d.places.map Prod.snd = [0] ∧
    transport d = .classified 1 [.int] := by
  decide +kernel

theorem same_allocation (w : Width) (old new : Bool)
    (st : SysvCallAllocation.State) (pre post : List SysvCallAllocation.Arg) :
    SysvCallAllocation.allocate st (pre ++ transport (declaration w old) :: post) =
    SysvCallAllocation.allocate st (pre ++ transport (declaration w new) :: post) := by
  rw [(same_machine_transport w old).2.2.2, (same_machine_transport w new).2.2.2]

/-- The ABI of a public object includes the interpretation of its field.
    A provider that never reads the field need not change its behavior.
    The witness is a reader of the public field, as in receive(Datum).
    This models a binary substitution, not a C program combining incompatible
    declarations in a single translation. -/
def objectBreak (w : Width) (a b : Bool) (start low high : Nat) : Prop :=
  ∃ v, fits w a v ∧ receive w a start low high v = v ∧ receive w b start low high v ≠ v

theorem object_break_iff (w : Width) (a b : Bool) (start low high : Nat)
    (valid : low < 2 ^ start) :
    objectBreak w a b start low high ↔ a ≠ b := by
  constructor
  · rintro ⟨v, _, before, after⟩ rfl
    exact after before
  · intro different
    obtain ⟨fitsOld, before, after⟩ := old_client w a b start low high valid
    exact ⟨_, fitsOld, before, after.mpr different⟩

structure Edit where
  w : Width
  old : Bool
  new : Bool

def cType (s : Bool) : String := if s then "int" else "unsigned int"

/-- The CLI projection for the isolated Datum.value edit and its one public
    reader. Keep the complete operands in each direction. The old and new
    field widths, positions, names, and affected symbol agree by assumption. -/
def report (e : Edit) : List String :=
  if probe e.w e.old = probe e.w e.new then ["NO_CHANGE"] else
    ["BREAKING", "type_field_type_changed", "Datum", "Field type changed: Datum::value",
     cType e.old, cType e.new, "value", "receive"]

theorem report_exact (e : Edit) :
    report e = if e.old = e.new then ["NO_CHANGE"] else
    ["BREAKING", "type_field_type_changed", "Datum", "Field type changed: Datum::value",
     cType e.old, cType e.new, "value", "receive"] := by
  have h : probe e.w e.old = probe e.w e.new ↔ e.old = e.new := by
    obtain ⟨a,b⟩ := probe_values e.w
    cases e.old <;> cases e.new <;> simp [a,b] <;> omega
  simp only [report, h]

theorem verdict_exact (e : Edit) (start low high : Nat) (valid : low < 2 ^ start) :
    (report e).head? = some "BREAKING" ↔ objectBreak e.w e.old e.new start low high := by
  rw [object_break_iff _ _ _ _ _ _ valid, report_exact]
  split <;> simp_all

/-- Width five is the existing native replacement fixture. -/
def sample (old new : Bool) : Edit := ⟨⟨4, by decide⟩, old, new⟩

def representative (e : Edit) : Edit :=
  if e.old = e.new then sample true true else sample e.old e.new

def basis := [sample true true, sample true false, sample false true]

theorem report_reduction (e : Edit) :
    representative e ∈ basis ∧ report (representative e) = report e := by
  rcases e with ⟨w, a, b⟩
  cases a <;> cases b <;> simp [representative, basis, report_exact, sample]

theorem minimum_reports (suite : List Edit)
    (covers : ∀ e, report e ∈ suite.map report) : 3 ≤ suite.length := by
  have distinct : (basis.map report).Nodup := by decide
  have subset : basis.map report ⊆ suite.map report := by
    intro row mem
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp mem
    exact covers e
  simpa [basis] using PackIndexing.required_length _ _ distinct subset

/- The fixed shape and the call transport reveal no sign. Each side may
   additionally expose its effective field sign, e.g. through a declaration
   or a type DIE. These are information bounds for that projection only.
   Instructions or another correlated fact could reveal a missing sign. -/
abbrev View := Width × Option Bool × Option Bool

def view (left right : Bool) (e : Edit) : View :=
  (e.w, if left then some e.old else none, if right then some e.new else none)

def verdict (e : Edit) := e.old != e.new

theorem verdict_evidence_iff (left right : Bool) :
    Exact (view left right) verdict ↔ left = true ∧ right = true := by
  constructor
  · intro exactness
    constructor
    · cases left with
      | true => rfl
      | false =>
        cases exactness.same_label (sample true true) (sample false true) rfl
    · cases right with
      | true => rfl
      | false =>
        cases exactness.same_label (sample true true) (sample true false) rfl
  · rintro ⟨rfl,rfl⟩
    exact ⟨fun (_, a, b) => a.getD false != b.getD false, fun _ => rfl⟩

theorem evidence_iff (left right : Bool) :
    (∃ checker : View → List String, ∀ e, checker (view left right e) = report e) ↔
    left = true ∧ right = true := by
  constructor
  · rintro ⟨checker, correct⟩
    apply (verdict_evidence_iff left right).mp
    refine ⟨fun v => (checker v).head? == some "BREAKING", ?_⟩
    intro e
    dsimp only
    rw [correct, report_exact]
    rcases e with ⟨_,a,b⟩
    cases a <;> cases b <;> rfl
  · rintro ⟨rfl,rfl⟩
    exact ⟨fun (w,a,b) => report ⟨w,a.getD false,b.getD false⟩, fun _ => rfl⟩

def signName (s : Bool) := if s then "signed" else "unsigned"

def exportRows : IO Unit := do
  for a in [true, false] do
    for b in [true, false] do
      IO.println (String.intercalate "\t" ([signName a, signName b] ++ report (sample a b)))

end AbiLean.SysvBitSign
