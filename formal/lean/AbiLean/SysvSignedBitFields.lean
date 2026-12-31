import AbiLean.SysvBitFieldTransport

/- Named signed and unsigned int bit-fields at offset zero on SysV LP64.
   Machine transport and decoded value are separate observations. -/
namespace AbiLean.SysvSignedBitFields

open AbiLean.ApiBasis.Record
open AbiLean.SysvBitFieldTransport (Field bits laneWord)
open AbiLean.SysvCallAllocation (Arg)

inductive Width | one | five | sixteen | thirtyTwo
  deriving DecidableEq

def widths : List Width := [.one, .five, .sixteen, .thirtyTwo]
theorem widths_cover (w : Width) : w ∈ widths := by cases w <;> decide

def count : Width → Nat
  | .one => 1 | .five => 5 | .sixteen => 16 | .thirtyTwo => 32

def field : Width → Field
  | .one => bits .int 1
  | .five => bits .int 5
  | .sixteen => bits .int 16
  | .thirtyTwo => bits .int 32

def declared (w : Width) (signed : Bool) : Decl :=
  { members := [{ (field w).member with rep := if signed then .signed else .unsigned }] }

def transport (decl : Decl) : Arg :=
  let slots := (decl.size + 7) / 8
  .classified slots ((List.range slots).filterMap (fun lane => laneWord lane decl.places))

theorem same_machine_transport (w : Width) (signed : Bool) :
    (declared w signed).size = 4 ∧ (declared w signed).align = 4 ∧
    ((declared w signed).places.map Prod.snd) = [0] ∧
    transport (declared w signed) = .classified 1 [.int] := by
  cases w <;> cases signed <;> decide

def signBit (width : Nat) : Nat := 2 ^ (width - 1)

def decode (width : Nat) (signed : Bool) (raw : Nat) : Int :=
  if signed && decide (signBit width ≤ raw) then Int.ofNat raw - Int.ofNat (2 ^ width)
  else Int.ofNat raw

/-- The little-endian window may cross an eightbyte boundary. The value
    observation is independent of all payload outside that window. -/
def window (start width object : Nat) : Nat :=
  object / 2 ^ start % 2 ^ width

theorem window_splice (start width low payload suffix : Nat)
    (lowFits : low < 2 ^ start) (payloadFits : payload < 2 ^ width) :
    window start width (low + 2 ^ start * (payload + 2 ^ width * suffix)) = payload := by
  have positive : 0 < (2 : Nat) ^ start := Nat.pow_pos (by decide)
  unfold window
  rw [Nat.add_mul_div_left _ _ positive, Nat.div_eq_of_lt lowFits]
  simp [Nat.add_mod, Nat.mod_eq_of_lt payloadFits]

def decodeWindow (start width : Nat) (signed : Bool) (object : Nat) : Int :=
  decode width signed (window start width object)

theorem decode_window_splice (start width low payload suffix : Nat) (signed : Bool)
    (lowFits : low < 2 ^ start) (payloadFits : payload < 2 ^ width) :
    decodeWindow start width signed (low + 2 ^ start * (payload + 2 ^ width * suffix)) =
      decode width signed payload := by
  simp [decodeWindow, window_splice _ _ _ _ _ lowFits payloadFits]

def changed (width raw : Nat) : Bool := decide (signBit width ≤ raw)

/-- For every bit pattern, the sign bit alone decides whether changing
    the declaration alters the decoded payload. -/
theorem sign_decides_value_change (width raw : Nat) :
    decode width true raw ≠ decode width false raw ↔ changed width raw = true := by
  by_cases high : signBit width ≤ raw
  · simp [decode, changed, high]
    have positive : 0 < (2 : Nat) ^ width := Nat.pow_pos (by decide)
    omega
  · simp [decode, changed, high]

def probes (w : Width) : List Nat :=
  if w = .one then [0, 1] else [0, signBit (count w), 2 ^ count w - 1]

def basis : List Nat := [0, 16]

theorem basis_covers (w : Width) (raw : Nat) :
    changed (count w) raw ∈ basis.map (changed 5) := by
  cases changed (count w) raw <;> decide

theorem basis_minimum (schedule : List Nat)
    (covers : ∀ raw, changed 5 raw ∈ schedule.map (changed 5)) : 2 ≤ schedule.length := by
  have distinct : (basis.map (changed 5)).Nodup := by decide
  have subset : basis.map (changed 5) ⊆ schedule.map (changed 5) := by
    intro value known
    obtain ⟨raw, _, rfl⟩ := List.mem_map.mp known
    exact covers raw
  simpa [basis] using PackIndexing.required_length _ _ distinct subset

def csvRow (width raw : Nat) : String :=
  ",".intercalate [toString width, toString raw, toString (decode width true raw),
    toString (decode width false raw)]

def windowRow (width raw : Nat) (background : Bool) : String :=
  let low := if background then 2 ^ 61 - 1 else 0
  let suffix := if background then 7 else 0
  let object := low + 2 ^ 61 * (raw + 2 ^ width * suffix)
  ",".intercalate [toString width, toString raw, toString (if background then 255 else 0 : Nat),
    toString (decodeWindow 61 width true object), toString (decodeWindow 61 width false object)]

end AbiLean.SysvSignedBitFields
