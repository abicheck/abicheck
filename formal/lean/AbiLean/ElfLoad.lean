/- SPDX-License-Identifier: Apache-2.0 -/
import Std

/-!
# A one-page ELF64 executable image

Linux x86-64, little endian, System V, ET_EXEC. There is exactly one RX
PT_LOAD starting at file offset zero, no section table, no interpreter,
no relocations and no zero-fill. Only bytes inside p_filesz are exposed.
Addresses are absolute. The entry must lie beyond the two headers.

This is a file-to-address specification for a canonical subset. Kernel
admission, existing mappings, process startup and execution are separate.
-/
namespace AbiLean.ElfLoad

structure Image where
  base : Nat
  entry : Nat
  bytes : List UInt8
  deriving Repr, DecidableEq

/- Specification. Each multi-byte field is the little-endian integer of
   the indicated slice. The minimum size covers even the last p_align. -/
def word (file : List UInt8) (off width : Nat) : Nat :=
  ((file.drop off).take width).foldr (fun b acc => b.toNat + 256 * acc) 0

def Bounds (size base entry : Nat) : Prop :=
  120 ≤ size ∧ size ≤ 4096 ∧ 65536 ≤ base ∧ base % 4096 = 0 ∧
  base + size ≤ 2^47 ∧ base + 120 ≤ entry ∧ entry < base + size

def Header (file : List UInt8) (base entry : Nat) : Prop :=
  base = word file 80 8 ∧ entry = word file 24 8 ∧
  Bounds file.length base entry ∧
  file.take 16 = [0x7f, 0x45, 0x4c, 0x46, 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0] ∧
  word file 16 2 = 2 ∧ word file 18 2 = 62 ∧ word file 20 4 = 1 ∧ -- type, machine, version
  word file 32 8 = 64 ∧ word file 40 8 = 0 ∧ word file 48 4 = 0 ∧ -- phoff, shoff, flags
  word file 52 2 = 64 ∧ word file 54 2 = 56 ∧ word file 56 2 = 1 ∧ -- header sizes, phnum
  word file 58 2 = 0 ∧ word file 60 2 = 0 ∧ word file 62 2 = 0 ∧ -- section metadata
  word file 64 4 = 1 ∧ word file 68 4 = 5 ∧ word file 72 8 = 0 ∧ -- LOAD, R+X, offset
  word file 88 8 = base ∧ word file 96 8 = file.length ∧ -- paddr, filesz
  word file 104 8 = file.length ∧ word file 112 8 = 4096 -- memsz, align

/- Parser. The prefix reader needs no temporary slices. The size guard
   prevents a short field from being mistaken for a zero-padded integer. -/
private def prefixLE : Nat → List UInt8 → Nat
  | k + 1, b :: bs => b.toNat + 256 * prefixLE k bs
  | _, _ => 0

private def get (file : List UInt8) (off width : Nat) : Nat :=
  prefixLE width (file.drop off)

private theorem get_word (file : List UInt8) (off width : Nat) :
    get file off width = word file off width := by
  unfold get word
  generalize file.drop off = bs
  induction width generalizing bs with
  | zero => simp [prefixLE]
  | succ k ih => cases bs <;> simp [prefixLE, ih]

def load (file : List UInt8) : Option Image :=
  let base := get file 80 8
  let entry := get file 24 8
  if (120 ≤ file.length ∧ file.length ≤ 4096 ∧ 65536 ≤ base ∧ base % 4096 = 0 ∧
      base + file.length ≤ 2^47 ∧ base + 120 ≤ entry ∧ entry < base + file.length) ∧
     file.take 16 = [0x7f, 0x45, 0x4c, 0x46, 2, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0] ∧
     get file 16 2 = 2 ∧ get file 18 2 = 62 ∧ get file 20 4 = 1 ∧
     get file 32 8 = 64 ∧ get file 40 8 = 0 ∧ get file 48 4 = 0 ∧
     get file 52 2 = 64 ∧ get file 54 2 = 56 ∧ get file 56 2 = 1 ∧
     get file 58 2 = 0 ∧ get file 60 2 = 0 ∧ get file 62 2 = 0 ∧
     get file 64 4 = 1 ∧ get file 68 4 = 5 ∧ get file 72 8 = 0 ∧
     get file 88 8 = base ∧ get file 96 8 = file.length ∧
     get file 104 8 = file.length ∧ get file 112 8 = 4096
  then some ⟨base, entry, file⟩ else none

theorem load_iff (file : List UInt8) (img : Image) :
    load file = some img ↔ img.bytes = file ∧ Header file img.base img.entry := by
  cases img
  simp only [load, Option.ite_none_right_eq_some, Option.some.injEq, Image.mk.injEq,
    get_word, Header, Bounds]
  constructor
  · rintro ⟨test, rfl, rfl, rfl⟩
    exact ⟨rfl, rfl, rfl, test⟩
  · rintro ⟨rfl, rfl, rfl, test⟩
    exact ⟨test, rfl, rfl, rfl⟩

variable {file : List UInt8} {img : Image}

theorem file_identity (ok : load file = some img) : img.bytes = file :=
  ((load_iff _ _).mp ok).1

theorem bounds (ok : load file = some img) : Bounds file.length img.base img.entry :=
  ((load_iff _ _).mp ok).2.2.2.1

/-- Read exactly n mapped bytes. Even an empty range must begin between
    the segment start and the one-past-the-end address, inclusive. -/
def window (img : Image) (addr n : Nat) : Option (List UInt8) :=
  if img.base ≤ addr ∧ addr + n ≤ img.base + img.bytes.length
  then some ((img.bytes.drop (addr - img.base)).take n) else none

theorem window_iff (img : Image) (addr n : Nat) (out : List UInt8) :
    window img addr n = some out ↔ img.base ≤ addr ∧
    addr + n ≤ img.base + img.bytes.length ∧ out = (img.bytes.drop (addr - img.base)).take n := by
  rw [window, Option.ite_none_right_eq_some, Option.some.injEq, and_assoc, eq_comm (b := out)]

variable {addr n : Nat} {out : List UInt8}

theorem window_length (ok : window img addr n = some out) : out.length = n := by
  obtain ⟨lo, hi, rfl⟩ := (window_iff _ _ _ _).mp ok
  apply List.length_take_of_le
  rw [List.length_drop]
  omega

/-- A relative slice of an extracted image agrees with a direct VA read. -/
theorem subwindow (ok : window img addr n = some out) (i k : Nat) (fit : i + k ≤ n) :
    window img (addr + i) k = some ((out.drop i).take k) := by
  obtain ⟨lo, hi, rfl⟩ := (window_iff _ _ _ _).mp ok
  rw [window_iff, List.drop_take, List.take_take, List.drop_drop,
    Nat.min_eq_left (show k ≤ n - i by omega), Nat.sub_add_comm lo]
  exact ⟨by omega, by omega, rfl⟩

theorem window_append {left right : List UInt8} {i k : Nat}
    (a : window img addr i = some left) (b : window img (addr + i) k = some right) :
    window img addr (i + k) = some (left ++ right) := by
  obtain ⟨lo, _, rfl⟩ := (window_iff _ _ _ _).mp a
  obtain ⟨_, hi, rfl⟩ := (window_iff _ _ _ _).mp b
  rw [window_iff, List.take_add, List.drop_drop, Nat.sub_add_comm lo]
  exact ⟨lo, by omega, rfl⟩

theorem window_split (img : Image) (addr i k : Nat) (out : List UInt8) :
    window img addr (i + k) = some out ↔ ∃ left right,
      window img addr i = some left ∧ window img (addr + i) k = some right ∧
      out = left ++ right := by
  constructor
  · intro ok
    have first := subwindow ok 0 i (by omega)
    have last := subwindow ok i k (by omega)
    simp only [Nat.add_zero] at first
    exact ⟨_, _, first, last, Option.some.inj (ok.symm.trans (window_append first last))⟩
  · rintro ⟨_, _, a, b, rfl⟩
    exact window_append a b

/-- Byte-for-byte correspondence to the original file at every position. -/
theorem mapped_byte (loaded : load file = some img) (ok : window img addr n = some out)
    (i : Nat) (inside : i < n) :
    out[i]? = file[addr - img.base + i]? ∧ out[i]? ≠ none := by
  have existsByte := List.getElem?_eq_getElem (l := out) (n := i)
    (by rw [window_length ok]; exact inside)
  constructor
  · obtain ⟨_, _, rfl⟩ := (window_iff _ _ _ _).mp ok
    rw [List.getElem?_take, if_pos inside, List.getElem?_drop, file_identity loaded]
  · rw [existsByte]
    simp

theorem whole_segment (loaded : load file = some img) :
    window img img.base file.length = some file := by
  rw [window_iff, file_identity loaded]
  simp

theorem entry_readable (loaded : load file = some img) :
    ∃ b, window img img.entry 1 = some [b] := by
  obtain ⟨_, _, _, _, _, lo, hi⟩ := bounds loaded
  have h : img.entry - img.base < file.length := by omega
  refine ⟨file[img.entry - img.base], ?_⟩
  rw [window_iff, file_identity loaded, List.drop_eq_getElem_cons h]
  exact ⟨by omega, by omega, rfl⟩

end AbiLean.ElfLoad
