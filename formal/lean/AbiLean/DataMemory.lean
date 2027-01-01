/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.GnuImage

/-!
# Relocation stores and loads on the same byte map

An aligned relocation writes eight bytes. The final load uses four
bytes of the very same memory. The untouched-byte result is stated for
any address outside an update, including addresses between two slots.
-/
namespace AbiLean.DataMemory
open DsoLoad (Bytes littleEndian)

abbrev Memory := Nat → Option UInt8

def load (mem : Memory) (p : Nat) : Nat → Option Nat
  | 0 => some 0
  | n+1 => do
    let byte ← mem p
    let rest ← load mem (p+1) n
    return byte.toNat + 256 * rest

def Contains (mem : Memory) (p : Nat) (bs : Bytes) : Prop :=
  ∀ i < bs.length, mem (p+i) = bs[i]?

def encode (v : Nat) : Nat → Bytes
  | 0 => []
  | n+1 => UInt8.ofNat v :: encode (v/256) n

def write (mem : Memory) (p v : Nat) : Memory :=
  fun a => if a < p ∨ p+8 ≤ a then mem a else (encode v 8)[a-p]?

def Apart (p n q m : Nat) := p+n ≤ q ∨ q+m ≤ p

variable {mem mem' : Memory} {p q a n m v : Nat} {bs : Bytes}

theorem Contains.load_eq (inside : Contains mem p bs) :
    load mem p bs.length = some (littleEndian bs) := by
  induction bs generalizing p with
  | nil => rfl
  | cons b rest ih =>
    have h : mem p = some b := by simpa using inside 0 (by simp)
    have t : Contains mem (p+1) rest := by
      intro i lt
      simpa [Nat.add_assoc,Nat.add_comm 1 i] using inside (i+1) (by simpa)
    rw [List.length_cons, load,h,ih t]
    rfl

theorem encode_length (v n) : (encode v n).length = n := by
  induction n generalizing v with
  | zero => rfl
  | succ n ih => simp [encode,ih]

theorem encode_value (fit : v < 256^n) : littleEndian (encode v n) = v := by
  induction n generalizing v with
  | zero =>
    simp only [Nat.pow_zero] at fit
    exact (show 0 = v by omega)
  | succ n ih =>
    have small : v / 256 < 256^n := by rw [Nat.pow_succ] at fit; omega
    change (UInt8.ofNat v).toNat + 256 * littleEndian (encode (v/256) n) = v
    rw [ih small,UInt8.toNat_ofNat]
    exact Nat.mod_add_div v 256

theorem load_bound (bs : Bytes) : littleEndian bs < 256^bs.length := by
  induction bs with
  | nil => decide
  | cons x xs ih =>
    rw [List.length_cons,Nat.pow_succ]
    change x.toNat + 256 * littleEndian xs < _
    have lim : x.toNat < 256 := x.toNat_lt_size
    omega

theorem write_bytes (mem : Memory) (p v : Nat) : Contains (write mem p v) p (encode v 8) := by
  intro i lt
  rw [encode_length] at lt
  rw [write,if_neg (by omega),Nat.add_sub_cancel_left]

theorem load_write (mem : Memory) (p : Nat) (fit : v < 2^64) :
    load (write mem p v) p 8 = some v := by
  have h := (write_bytes mem p v).load_eq
  rw [encode_length,encode_value (show v < 256^8 from fit)] at h
  exact h

theorem unchanged (mem : Memory) (v : Nat) (out : a < p ∨ p+8 ≤ a) :
    write mem p v a = mem a := if_pos out

theorem load_same (h : ∀ i < n, mem (p+i) = mem' (p+i)) :
    load mem p n = load mem' p n := by
  induction n generalizing p with
  | zero => rfl
  | succ n ih =>
    have head : mem p = mem' p := h 0 (Nat.succ_pos _)
    have tail : load mem (p+1) n = load mem' (p+1) n := by
      apply ih
      intro i lt
      simpa [Nat.add_assoc,Nat.add_comm 1 i] using h (i+1) (Nat.succ_lt_succ lt)
    rw [load,load,head,tail]

theorem load_apart (mem : Memory) (v : Nat) (sep : Apart p n q 8) :
    load (write mem q v) p n = load mem p n := by
  apply load_same
  intro i lt
  apply unchanged
  unfold Apart at sep
  omega

theorem commute (mem : Memory) (x y : Nat) (sep : Apart p 8 q 8) :
    write (write mem p x) q y = write (write mem q y) p x := by
  funext a
  unfold Apart at sep
  unfold write
  split <;> split <;> first | rfl | omega

end AbiLean.DataMemory
