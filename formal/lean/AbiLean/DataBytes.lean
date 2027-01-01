/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataParse

/-!
# First differing byte of two successful reads

Offsets are relative to each operand. The two virtual addresses and the
two positions in the ELF files can differ even when the words agree.
-/
namespace AbiLean.DataBytes
open DataMemory (Memory load)
open DataImage (Ordered byte)
open GnuImage (Image read Covers offsetOf)

variable {m m' : Memory} {a b n x y : Nat} {i j : Image} {k l : Fin 4}

/-- Equal-width little-endian loads retain every byte, including high zeros. -/
theorem load_eq_iff (left : load m a n = some x) (right : load m' b n = some y) :
    x = y ↔ ∀ t < n, m (a+t) = m' (b+t) := by
  induction n generalizing a b x y with
  | zero =>
    simp [load] at left right
    simp [← left,← right]
  | succ n ih =>
    rw [load] at left right
    obtain ⟨u,hu,tail⟩ := Option.bind_eq_some.mp left
    obtain ⟨p,hp,ex⟩ := Option.bind_eq_some.mp tail
    obtain ⟨v,hv,tail⟩ := Option.bind_eq_some.mp right
    obtain ⟨q,hq,ey⟩ := Option.bind_eq_some.mp tail
    change some (u.toNat + 256 * p) = some x at ex
    change some (v.toNat + 256 * q) = some y at ey
    cases ex
    cases ey
    have rest := ih hp hq
    constructor
    · intro eq
      have ub : u.toNat < 256 := u.toNat_lt_size
      have vb : v.toNat < 256 := v.toNat_lt_size
      have head : u = v := UInt8.toNat_inj.mp (by omega)
      have tail : p = q := by omega
      intro t ht
      cases t with
      | zero => simp [hu,hv,head]
      | succ t =>
        simpa [Nat.add_assoc,Nat.add_comm 1 t] using rest.mp tail t (Nat.lt_of_succ_lt_succ ht)
    · intro all
      have head : u = v := by simpa [hu,hv] using all 0 (Nat.succ_pos n)
      have tail : p = q := by
        apply rest.mpr
        intro t ht
        simpa [Nat.add_assoc,Nat.add_comm 1 t] using all (t+1) (Nat.succ_lt_succ ht)
      rw [head,tail]

theorem word_eq_iff (oi : Ordered i) (oj : Ordered j)
    (left : ElfCall.word (read i) a = some x) (right : ElfCall.word (read j) b = some y) :
    x = y ↔ ∀ t < 4, byte i (a+t) = byte j (b+t) :=
  load_eq_iff (oi.word left).1 (oj.word right).1

theorem word_segment (oi : Ordered i) (left : ElfCall.word (read i) a = some x) :
    ∃ s ∈ i.loads, Covers i.raw s a 4 ∧
      ∀ t < 4, ∃ v : UInt8, byte i (a+t) = some v ∧ i.raw[offsetOf s a + t]? = some v := by
  obtain ⟨bs,hit,_⟩ := Option.bind_eq_some.mp left
  obtain ⟨len,inside,s,mem,cov,raw⟩ := oi.bytes hit
  refine ⟨s,mem,cov,?_⟩
  intro t lt
  have bound : t < bs.length := by omega
  have present := (inside t bound).trans (List.getElem?_eq_getElem bound)
  exact ⟨_,present,(raw t lt).symm.trans present⟩

/-- The earliest changed byte, in increasing address order. -/
def First (i : Image) (a : Nat) (j : Image) (b : Nat) (k : Fin 4) : Prop :=
  (∀ t < k.val, byte i (a+t) = byte j (b+t)) ∧
    ∃ u v : UInt8, byte i (a+k.val) = some u ∧ byte j (b+k.val) = some v ∧ u ≠ v

theorem First.changed (first : First i a j b k) : byte i (a+k.val) ≠ byte j (b+k.val) := by
  obtain ⟨u,v,hu,hv,ne⟩ := first.2
  rw [hu,hv]
  exact fun eq => ne (Option.some.inj eq)

theorem First.unique (first : First i a j b k) (second : First i a j b l) : k = l := by
  apply Fin.ext
  have h₁ : ¬ k.val < l.val := fun lt => first.changed (second.1 _ lt)
  have h₂ : ¬ l.val < k.val := fun lt => second.changed (first.1 _ lt)
  omega

private theorem compareBytes (f g : Memory) (n : Nat) :
    (∀ t < n, f t = g t) ∨ ∃ k < n, (∀ t < k, f t = g t) ∧ f k ≠ g k := by
  induction n with
  | zero => simp
  | succ n ih =>
    rcases ih with all | ⟨k,lt,earlier,ne⟩
    · by_cases eq : f n = g n
      · left
        intro t ht
        rcases Nat.lt_or_eq_of_le (Nat.le_of_lt_succ ht) with lt | rfl
        · exact all _ lt
        · exact eq
      · exact .inr ⟨n,Nat.lt_succ_self _,all,eq⟩
    · exact .inr ⟨k,by omega,earlier,ne⟩

theorem word_ne_iff (oi : Ordered i) (oj : Ordered j)
    (left : ElfCall.word (read i) a = some x) (right : ElfCall.word (read j) b = some y) :
    x ≠ y ↔ ∃ k : Fin 4, First i a j b k := by
  have eq := word_eq_iff oi oj left right
  constructor
  · intro diff
    rcases compareBytes (fun t => byte i (a+t)) (fun t => byte j (b+t)) 4 with
      same | ⟨t,lt,earlier,ne⟩
    · exact False.elim (diff (eq.mpr same))
    · obtain ⟨_,_,_,si⟩ := word_segment oi left
      obtain ⟨_,_,_,sj⟩ := word_segment oj right
      obtain ⟨u,hu,_⟩ := si t lt
      obtain ⟨v,hv,_⟩ := sj t lt
      exact ⟨⟨t,lt⟩,earlier,u,v,hu,hv,fun h => ne (hu.trans (h ▸ hv.symm))⟩
  · rintro ⟨k,first⟩ same
    exact first.changed (eq.mp same k.val k.isLt)

/-- The unchanged prefix and the differing byte have concrete file offsets
in the same segments as their respective four-byte reads. -/
theorem First.raw (first : First i a j b k) (oi : Ordered i) (oj : Ordered j)
    (left : ElfCall.word (read i) a = some x) (right : ElfCall.word (read j) b = some y) :
    ∃ s ∈ i.loads, ∃ r ∈ j.loads, Covers i.raw s a 4 ∧ Covers j.raw r b 4 ∧
      (∀ t < k.val, ∃ v : UInt8, i.raw[offsetOf s a + t]? = some v ∧
        j.raw[offsetOf r b + t]? = some v) ∧
      ∃ u v : UInt8, byte i (a+k.val) = some u ∧ byte j (b+k.val) = some v ∧
        i.raw[offsetOf s a + k.val]? = some u ∧ j.raw[offsetOf r b + k.val]? = some v ∧
        u ≠ v := by
  obtain ⟨s,hs,cs,si⟩ := word_segment oi left
  obtain ⟨r,hr,cr,sj⟩ := word_segment oj right
  refine ⟨s,hs,r,hr,cs,cr,?_,?_⟩
  · intro t lt
    have inRange := Nat.lt_trans lt k.isLt
    obtain ⟨u,hu,fu⟩ := si t inRange
    obtain ⟨v,hv,fv⟩ := sj t inRange
    have same := hu.symm.trans ((first.1 t lt).trans hv)
    exact ⟨u,fu,fv.trans same.symm⟩
  · obtain ⟨u,hu,fu⟩ := si _ k.isLt
    obtain ⟨v,hv,fv⟩ := sj _ k.isLt
    exact ⟨u,v,hu,hv,fu,fv,fun eq => first.changed (hu.trans (eq ▸ hv.symm))⟩

open DataMemory (encode)

/-- First differing little-endian byte of the low 32 bits of two values. -/
def Digit (x y : Nat) (k : Fin 4) : Prop :=
  (∀ t : Fin 4, t.val < k.val → (encode x 4)[t.val]? = (encode y 4)[t.val]?) ∧
    (encode x 4)[k.val]? ≠ (encode y 4)[k.val]?

instance (x y : Nat) (k : Fin 4) : Decidable (Digit x y k) := by
  unfold Digit
  infer_instance

theorem word_byte (oi : Ordered i) (left : ElfCall.word (read i) a = some x) :
    ∀ t < 4, byte i (a+t) = (encode x 4)[t]? := by
  obtain ⟨loaded,fit⟩ := oi.word left
  have encoded : DataMemory.Contains (fun t => (encode x 4)[t]?) 0 (encode x 4) := by
    intro t _
    simp
  have readback := encoded.load_eq
  rw [DataMemory.encode_length,DataMemory.encode_value (show x < 256^4 from fit)] at readback
  simpa using (load_eq_iff loaded readback).mp rfl

theorem first_iff (oi : Ordered i) (oj : Ordered j)
    (left : ElfCall.word (read i) a = some x) (right : ElfCall.word (read j) b = some y) :
    First i a j b k ↔ Digit x y k := by
  have hi := word_byte oi left
  have hj := word_byte oj right
  constructor
  · intro first
    constructor
    · intro t lt
      rw [← hi _ t.isLt,← hj _ t.isLt]
      exact first.1 _ lt
    · rw [← hi _ k.isLt,← hj _ k.isLt]
      exact first.changed
  · intro diff
    constructor
    · intro t lt
      have bound := Nat.lt_trans lt k.isLt
      rw [hi _ bound,hj _ bound]
      exact diff.1 ⟨t,bound⟩ lt
    · obtain ⟨_,_,_,si⟩ := word_segment oi left
      obtain ⟨_,_,_,sj⟩ := word_segment oj right
      obtain ⟨u,hu,_⟩ := si _ k.isLt
      obtain ⟨v,hv,_⟩ := sj _ k.isLt
      have ne := diff.2
      rw [← hi _ k.isLt,← hj _ k.isLt,hu,hv] at ne
      exact ⟨u,v,hu,hv,fun eq => ne (congrArg some eq)⟩

end AbiLean.DataBytes
