/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageRead
import AbiLean.DataBytes

/-!
# Joint realization of little-endian reads

Both reads observe one memory, without an intervening write. Their
addresses, alignments and lengths can differ. Only bytes at equal
physical addresses constrain the two results.
-/
namespace AbiLean.AliasBytes
open DataMemory (Memory load Contains encode encode_length encode_value)

def Joint (p n q m x y : Nat) : Prop :=
  ∃ mem : Memory, load mem p n = some x ∧ load mem q m = some y

def Agree (p n q m x y : Nat) : Prop :=
  ∀ i < n, ∀ j < m, p+i = q+j → (encode x n)[i]? = (encode y m)[j]?

instance (p n q m x y : Nat) : Decidable (Agree p n q m x y) := by
  unfold Agree
  infer_instance

/-- Use the first encoding on its range and the second on the rest
of their union. Keep the input memory everywhere else. -/
def place (mem : Memory) (p n q m x y : Nat) : Memory := fun addr =>
  if p ≤ addr ∧ addr < p+n then (encode x n)[addr-p]?
  else if q ≤ addr ∧ addr < q+m then (encode y m)[addr-q]?
  else mem addr

variable {mem : Memory} {p n q m x y i j : Nat}

theorem byte_at (ok : load mem p n = some x) (lt : i < n) :
    mem (p+i) = (encode x n)[i]? :=
  PageRead.load_contains ok i (by rwa [encode_length])

theorem present (ok : load mem p n = some x) (lt : i < n) : mem (p+i) ≠ none := by
  rw [byte_at ok lt,List.getElem?_eq_getElem (by rwa [encode_length])]
  exact Option.some_ne_none _

theorem fits (ok : load mem p n = some x) : x < 256^n := by
  have inside := (PageRead.load_contains ok).load_eq
  have bound := DataMemory.load_bound (encode x n)
  rw [encode_length] at inside bound
  rw [Option.some.inj (ok.symm.trans inside)]
  exact bound

theorem from_bytes (fit : x < 256^n)
    (bytes : ∀ i < n, mem (p+i) = (encode x n)[i]?) : load mem p n = some x := by
  have inside : Contains mem p (encode x n) := by
    intro i lt
    rw [encode_length] at lt
    exact bytes i lt
  have ok := inside.load_eq
  rwa [encode_length,encode_value fit] at ok

theorem place_left (mem : Memory) (fit : x < 256^n) (q m y : Nat) :
    load (place mem p n q m x y) p n = some x := by
  apply from_bytes fit
  intro i lt
  rw [place,if_pos ⟨Nat.le_add_right _ _,Nat.add_lt_add_left lt _⟩,Nat.add_sub_cancel_left]

theorem place_right (mem : Memory) (fit : y < 256^m) (agree : Agree p n q m x y) :
    load (place mem p n q m x y) q m = some y := by
  apply from_bytes fit
  intro j lt
  rw [place]
  split
  · exact agree (q+j-p) (by omega) j lt (by omega)
  · rw [if_pos ⟨Nat.le_add_right _ _,Nat.add_lt_add_left lt _⟩,Nat.add_sub_cancel_left]

theorem place_outside (mem : Memory) (x y : Nat)
    (left : i < p ∨ p+n ≤ i) (right : i < q ∨ q+m ≤ i) :
    place mem p n q m x y i = mem i := by
  rw [place,if_neg (by omega),if_neg (by omega)]

theorem joint_iff :
    Joint p n q m x y ↔ x < 256^n ∧ y < 256^m ∧ Agree p n q m x y := by
  constructor
  · rintro ⟨mem,a,b⟩
    refine ⟨fits a,fits b,?_⟩
    intro i hi j hj alias
    rw [← byte_at a hi,← byte_at b hj,alias]
  · rintro ⟨fx,fy,agree⟩
    let empty : Memory := fun _ => none
    exact ⟨place empty p n q m x y,place_left empty fx q m y,place_right empty fy agree⟩

instance (p n q m x y : Nat) : Decidable (Joint p n q m x y) :=
  decidable_of_iff _ joint_iff.symm

theorem words_iff :
    Joint p 4 q 4 x y ↔ x < 2^32 ∧ y < 2^32 ∧ Agree p 4 q 4 x y :=
  joint_iff

theorem Joint.shared (ok : Joint p n q m x y) (hi : i < n) (hj : j < m)
    (alias : p+i = q+j) :
    ∃ b : UInt8, (encode x n)[i]? = some b ∧ (encode y m)[j]? = some b := by
  have same := (joint_iff.mp ok).2.2 i hi j hj alias
  have a := List.getElem?_eq_getElem (l := encode x n) (n := i) (by rwa [encode_length])
  exact ⟨_,a,same.symm.trans a⟩

theorem Joint.symm (ok : Joint p n q m x y) : Joint q m p n y x := by
  obtain ⟨mem,a,b⟩ := ok
  exact ⟨mem,b,a⟩

theorem of_reads {left right : PageRead.Policy}
    (a : PageRead.read mem left p n = some (.value x))
    (b : PageRead.read mem right q m = some (.value y)) : Joint p n q m x y :=
  ⟨mem,(PageRead.value_iff.mp a).2,(PageRead.value_iff.mp b).2⟩

theorem of_words {img : GnuImage.Image} (oi : DataImage.Ordered img)
    (a : ElfCall.word (GnuImage.read img) p = some x)
    (b : ElfCall.word (GnuImage.read img) q = some y) : Joint p 4 q 4 x y :=
  ⟨DataImage.byte img,(oi.word a).1,(oi.word b).1⟩

/-- Move the ranges while preserving precisely which byte positions coincide. -/
theorem relocate {p' q' : Nat}
    (aliases : ∀ i < n, ∀ j < m, p+i = q+j ↔ p'+i = q'+j) :
    Joint p n q m x y ↔ Joint p' n q' m x y := by
  rw [joint_iff,joint_iff]
  have same : Agree p n q m x y ↔ Agree p' n q' m x y :=
    ⟨fun h i hi j hj eq => h i hi j hj ((aliases i hi j hj).mpr eq),
     fun h i hi j hj eq => h i hi j hj ((aliases i hi j hj).mp eq)⟩
  rw [same]

theorem same :
    Joint p n p n x y ↔ x < 256^n ∧ x = y := by
  constructor
  · rintro ⟨_,a,b⟩
    exact ⟨fits a,Option.some.inj (a.symm.trans b)⟩
  · rintro ⟨fit,rfl⟩
    exact joint_iff.mpr ⟨fit,fit,fun i _ j _ eq => by rw [Nat.add_left_cancel eq]⟩

theorem separate (away : DataMemory.Apart p n q m) :
    Joint p n q m x y ↔ x < 256^n ∧ y < 256^m := by
  rw [joint_iff]
  have agree : Agree p n q m x y := by
    intro i hi j hj alias
    unfold DataMemory.Apart at away
    omega
  simp [agree]

end AbiLean.AliasBytes
