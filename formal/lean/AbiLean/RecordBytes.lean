/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoLoad
import AbiLean.DataMemory
import AbiLean.DsoCall

/-!
# A contiguous little-endian record of four-byte integers

The input is an ordered list of leaves. No field names, alignment
padding or layout choices are inferred from the bytes. Exact integer
round trips require the range used in the direct-read source fragment.
The byte decoder also handles unaligned offsets in arbitrary images.
-/
namespace AbiLean.RecordBytes
open DsoLoad (littleEndian)
open SysvAccessProjection (load32)

def Fits (n : Int) : Prop := 0 ≤ n ∧ n < 2^31

instance (n : Int) : Decidable (Fits n) := by unfold Fits; infer_instance

def encode : List Int → List UInt8
  | [] => []
  | n :: ns => DataMemory.encode n.toNat 4 ++ encode ns

def load (bs : List UInt8) (off : Nat) : Option Nat :=
  if off + 4 ≤ bs.length then some (littleEndian ((bs.drop off).take 4)) else none

theorem size (xs : List Int) : (encode xs).length = 4 * xs.length := by
  induction xs with
  | nil => rfl
  | cons n ns ih =>
    rw [encode,List.length_append,DataMemory.encode_length,ih,List.length_cons]
    omega

theorem append (xs ys : List Int) : encode (xs ++ ys) = encode xs ++ encode ys := by
  induction xs with
  | nil => rfl
  | cons n ns ih => rw [List.cons_append,encode,encode,ih,List.append_assoc]

theorem missing (xs : List Int) (j : Nat) :
    load (encode xs) (4*j) = none ↔ xs.length ≤ j := by
  rw [load,size]
  split
  · simp; omega
  · simp; omega

theorem slice {xs : List Int} {j : Nat} {n : Int} (atIndex : xs[j]? = some n) :
    ((encode xs).drop (4*j)).take 4 = DataMemory.encode n.toNat 4 := by
  induction xs generalizing j with
  | nil => simp at atIndex
  | cons x xs ih =>
    cases j with
    | zero =>
      rw [List.getElem?_cons_zero] at atIndex
      cases atIndex
      exact List.take_left (DataMemory.encode n.toNat 4) (encode xs)
    | succ j =>
      rw [List.getElem?_cons_succ] at atIndex
      rw [encode,show 4*(j+1) = (DataMemory.encode x.toNat 4).length + 4*j by
        rw [DataMemory.encode_length]; omega,List.drop_append]
      exact ih atIndex

theorem read {xs : List Int} {j : Nat} {n : Int} (atIndex : xs[j]? = some n)
    (fit : Fits n) : load (encode xs) (4*j) = some n.toNat := by
  have inside := (List.getElem?_eq_some_iff.mp atIndex).choose
  have exact : n.toNat < 256^4 := by unfold Fits at fit; omega
  rw [load,size,if_pos (by omega),slice atIndex,DataMemory.encode_value exact]

theorem load_eq (bs : List UInt8) (off : Nat) : load bs off = load32 bs off := by
  have length := List.length_drop (l := bs) (i := off)
  unfold load load32
  generalize bs.drop off = suffix at length ⊢
  match suffix with
  | [] | [_] | [_,_] | [_,_,_] =>
    rw [if_neg (by simp at length; omega)]
  | a :: b :: c :: d :: rest =>
    rw [if_pos (by simp at length; omega)]
    rfl

theorem shape {c d : ElfLoad.Image} {got symbol sz : Nat} {o : DsoCall.Observation}
    (h : DsoCall.Shape c d got symbol sz o) :
    load o.leaf.record o.leaf.off = some o.leaf.value := by
  rw [load_eq]
  exact ((SysvAccessProjection.checked ..).mp (DsoCall.model h)).2

theorem word {img : ElfLoad.Image} {addr count off : Nat} {bs : List UInt8}
    (window : ElfLoad.window img addr count = some bs) (fit : off+4 ≤ count) :
    ElfCall.word (ElfLoad.window img) (addr+off) = load bs off := by
  rw [ElfCall.word,ElfLoad.subwindow window off 4 fit,load_eq,← ElfProjection.take_load]
  rfl

/-- Every aligned load, including the first missing word. -/
theorem at_word {xs : List Int} (fits : ∀ n ∈ xs, Fits n) (j : Nat) :
    load (encode xs) (4*j) = (xs[j]?).map Int.toNat := by
  cases atIndex : xs[j]? with
  | none => exact (missing xs j).mpr (List.getElem?_eq_none_iff.mp atIndex)
  | some n => exact read atIndex (fits n (List.mem_of_getElem? atIndex))

theorem read_iff {xs : List Int} {j v : Nat} (fits : ∀ n ∈ xs, Fits n) :
    load (encode xs) (4*j) = some v ↔ xs[j]? = some (Int.ofNat v) := by
  rw [at_word fits,Option.map_eq_some']
  constructor
  · rintro ⟨n,hit,rfl⟩
    rw [Int.ofNat_eq_coe,Int.toNat_of_nonneg (fits n (List.mem_of_getElem? hit)).1]
    exact hit
  · intro hit
    exact ⟨_,hit,rfl⟩

theorem roundtrip {xs : List Int} (fits : ∀ n ∈ xs, Fits n) (j : Nat) :
    (load (encode xs) (4*j)).map Int.ofNat = xs[j]? := by
  rw [at_word fits]
  cases hit : xs[j]? with
  | none => rfl
  | some n =>
    exact congrArg some (Int.toNat_of_nonneg (fits n (List.mem_of_getElem? hit)).1)

theorem encode_eq_iff {xs ys : List Int} (left : ∀ n ∈ xs, Fits n)
    (right : ∀ n ∈ ys, Fits n) : encode xs = encode ys ↔ xs = ys := by
  constructor
  · intro eq
    apply List.ext_getElem?
    intro j
    rw [← roundtrip left,← roundtrip right,eq]
  · exact congrArg encode

/-- An identified record in this particular DSO model is exactly eight
bytes. With an aligned displacement its result selects one of two leaves. -/
theorem typed_shape {c d : ElfLoad.Image} {got symbol sz j : Nat} {o : DsoCall.Observation}
    {xs : List Int} (h : DsoCall.Shape c d got symbol sz o)
    (record : o.leaf.record = encode xs) (fits : ∀ n ∈ xs, Fits n)
    (off : o.leaf.off = 4*j) :
    xs.length = 2 ∧ j < 2 ∧ xs[j]? = some (Int.ofNat o.leaf.value) := by
  have actual := shape h
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,window,_,_,fit,_⟩ := h
  have bytes := ElfLoad.window_length window
  rw [record,size] at bytes
  rw [record,off] at actual
  exact ⟨by omega,by omega,(read_iff fits).mp actual⟩

end AbiLean.RecordBytes
