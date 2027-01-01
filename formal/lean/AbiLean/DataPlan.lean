/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataMemory

/-!
# A list of eight-byte relocations on one memory

Separation is required for independent final slot values and reordering.
Bytes outside all writes remain unchanged even if writes overlap. The
encoding is little-endian and a full-width read requires a 64-bit value.
-/
namespace AbiLean.DataPlan
open DataMemory (Memory Apart Contains write load encode)

structure Patch where
  addr : Nat
  value : Nat
  deriving DecidableEq, Repr

def applyAll (mem : Memory) : List Patch → Memory
  | [] => mem
  | p :: rest => applyAll (write mem p.addr p.value) rest

abbrev Separate (ps : List Patch) : Prop :=
  List.Pairwise (fun a b => Apart a.addr 8 b.addr 8) ps

def Covers (p : Patch) (addr : Nat) : Prop := p.addr ≤ addr ∧ addr < p.addr + 8

variable (mem : Memory) {ps qs : List Patch} {p : Patch} {addr n : Nat}

theorem frame (away : ∀ p ∈ ps, ¬ Covers p addr) :
    applyAll mem ps addr = mem addr := by
  induction ps generalizing mem with
  | nil => rfl
  | cons p rest ih =>
    have out := away p (List.mem_cons_self _ _)
    unfold Covers at out
    rw [applyAll,ih _ (fun _ h => away _ (List.mem_cons_of_mem _ h))]
    exact DataMemory.unchanged mem p.value (by omega)

theorem load_frame (away : ∀ p ∈ ps, Apart addr n p.addr 8) :
    load (applyAll mem ps) addr n = load mem addr n := by
  apply DataMemory.load_same
  intro i lt
  apply frame
  intro p hit
  have sep := away p hit
  unfold Apart at sep
  unfold Covers
  omega

theorem byte_slot (sep : Separate ps) (hit : p ∈ ps) (inside : Covers p addr) :
    applyAll mem ps addr = (encode p.value 8)[addr-p.addr]? := by
  induction ps generalizing mem with
  | nil => cases hit
  | cons q rest ih =>
    obtain ⟨disjoint,tail⟩ := List.pairwise_cons.mp sep
    rw [applyAll]
    rcases List.mem_cons.mp hit with rfl | later
    · have untouched : ∀ r ∈ rest, ¬ Covers r addr := by
        intro r mr
        have apart := disjoint r mr
        unfold Apart at apart
        unfold Covers at *
        omega
      rw [frame _ untouched,write,if_neg (by unfold Covers at inside; omega)]
    · exact ih _ tail later

theorem bytes_slot (sep : Separate ps) (hit : p ∈ ps) :
    Contains (applyAll mem ps) p.addr (encode p.value 8) := by
  intro i lt
  rw [DataMemory.encode_length] at lt
  rw [byte_slot mem sep hit (by unfold Covers; omega),Nat.add_sub_cancel_left]

theorem load_slot (sep : Separate ps) (hit : p ∈ ps) (fit : p.value < 2^64) :
    load (applyAll mem ps) p.addr 8 = some p.value := by
  have h := (bytes_slot mem sep hit).load_eq
  rw [DataMemory.encode_length,DataMemory.encode_value (show p.value < 256^8 from fit)] at h
  exact h

/-- A pointwise specification independent of the traversal order. It
also describes unchanged unmapped addresses, where the result is none. -/
def Byte (ps : List Patch) (addr : Nat) (v : Option UInt8) : Prop :=
  (∃ p ∈ ps, Covers p addr ∧ (encode p.value 8)[addr-p.addr]? = v) ∨
  ((∀ p ∈ ps, ¬ Covers p addr) ∧ mem addr = v)

theorem byte_iff (sep : Separate ps) {v : Option UInt8} :
    applyAll mem ps addr = v ↔ Byte mem ps addr v := by
  constructor
  · intro h
    by_cases hit : ∃ p ∈ ps, Covers p addr
    · obtain ⟨p,m,c⟩ := hit
      exact .inl ⟨p,m,c,(byte_slot mem sep m c).symm.trans h⟩
    · have away : ∀ p ∈ ps, ¬ Covers p addr := fun p m c => hit ⟨p,m,c⟩
      exact .inr ⟨away,(frame mem away).symm.trans h⟩
  · rintro (⟨p,m,c,h⟩ | ⟨away,h⟩)
    · exact (byte_slot mem sep m c).trans h
    · exact (frame mem away).trans h

theorem reorder (sep : Separate ps) (perm : ps.Perm qs) :
    applyAll mem ps = applyAll mem qs := by
  have other : Separate qs := perm.pairwise sep (fun {_ _} h => Or.symm h)
  funext a
  apply (byte_iff mem sep).mpr
  simp only [Byte,perm.mem_iff]
  exact (byte_iff mem other).mp rfl

end AbiLean.DataPlan
