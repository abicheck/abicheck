/-! One rule for an integer slot, at every width and in every carrier.

A client built against the old declaration and a library built against the new
one share a slot: a register, a field or a variable. The slot holds `n` bits.
Each side turns those bits into a number by the signedness its own header
declares. The model starts after transport: both sides see the same `n` bits.
-/

namespace AbiLean.ScalarSlot

/-- The number that a declaration reads from the bits of a slot. -/
def read {n : Nat} (signed : Bool) (bits : BitVec n) : Int :=
  if signed then bits.toInt else bits.toNat

/-- The bits of -1, all ones. -/
def probe (n : Nat) : BitVec n := BitVec.allOnes n

theorem read_unsigned_probe (n : Nat) : read false (probe n) = 2 ^ n - 1 := by
  simp only [read, probe, BitVec.toNat_allOnes, Bool.false_eq_true, if_false]
  have := Nat.one_le_two_pow (n := n)
  push_cast [Int.ofNat_sub this]
  rfl

theorem read_signed_probe {n : Nat} (pos : 0 < n) : read true (probe n) = -1 := by
  have h : 2 ^ n = 2 * 2 ^ (n - 1) := by
    obtain ⟨m, rfl⟩ : ∃ m, n = m + 1 := ⟨n - 1, by omega⟩
    simp [Nat.pow_succ, Nat.mul_comm]
  have := Nat.one_le_two_pow (n := n - 1)
  simp only [read, probe, if_true, BitVec.toInt, BitVec.toNat_allOnes]
  rw [if_neg (by omega)]
  omega

/-- One stored value decides the question at every width. A client that
stores -1 finds every sign change, and nothing else about the width matters. -/
theorem probe_iff {n : Nat} (pos : 0 < n) (old new : Bool) :
    read old (probe n) = read new (probe n) ↔ old = new := by
  have p : (1 : Int) ≤ 2 ^ n := by exact_mod_cast Nat.one_le_two_pow (n := n)
  cases old <;> cases new <;>
    simp only [read_unsigned_probe, read_signed_probe pos, reduceCtorEq, iff_false, iff_true]
    <;> omega

/-- Both sides agree on every value exactly when the signedness is equal.
There is no width from which a sign change becomes compatible. -/
theorem compatible_iff {n : Nat} (pos : 0 < n) (old new : Bool) :
    (∀ bits : BitVec n, read old bits = read new bits) ↔ old = new :=
  ⟨fun same => (probe_iff pos old new).mp (same _), fun h _ => by rw [h]⟩

/-- A carrier (parameter, return, field, element, variable) delivers the bits
of its slot. The verdict does not depend on which one it is. -/
theorem carrier_irrelevant {State : Type} {n : Nat} (pos : 0 < n)
    (slot : State → BitVec n) (reaches : ∀ b, ∃ s, slot s = b) (old new : Bool) :
    (∀ s, read old (slot s) = read new (slot s)) ↔ old = new := by
  rw [← compatible_iff pos]
  constructor
  · intro same b
    obtain ⟨s, rfl⟩ := reaches b
    exact same s
  · exact fun same s => same _

/-- The values that both declarations read alike: those with a clear top bit.
A client that stores only such values keeps working, which is why the change
can pass a test suite. -/
theorem agrees_of_small {n : Nat} (bits : BitVec n) (small : 2 * bits.toNat < 2 ^ n)
    (old new : Bool) : read old bits = read new bits := by
  have h : bits.toInt = bits.toNat := by simp [BitVec.toInt, small]
  cases old <;> cases new <;> simp [read, h]

end AbiLean.ScalarSlot
