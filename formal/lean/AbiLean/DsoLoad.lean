/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ElfLoad

/-!
# Canonical dynamically linked ELF64 images

A sectionless Linux AMD64 executable or shared object fits in one file
page. Two PT_LOAD mappings exhaust the file. The logical RW range starts
a page after the logical RX range ends. All addresses are link-time VAs.
The kernel's page rounding, actual ASLR bias, dynamic entries, relocations
and symbol resolution are separate from this header and file mapping.
-/
namespace AbiLean.DsoLoad

abbrev Bytes := List UInt8

structure Image where
  rx : ElfLoad.Image
  rw : ElfLoad.Image
  dyn : Nat
  dynSize : Nat
  deriving Repr, DecidableEq

def read (img : Image) (va n : Nat) : Option Bytes :=
  if va < img.rw.base then ElfLoad.window img.rx va n else ElfLoad.window img.rw va n

def littleEndian (bytes : Bytes) : Nat :=
  bytes.foldr (fun b acc => b.toNat + 256 * acc) 0

def uint (img : Image) (va n : Nat) : Option Nat := (read img va n).map littleEndian

/-- NUL-terminated /lib64/ld-linux-x86-64.so.2. -/
def interpreter : Bytes :=
  [47,108,105,98,54,52,47,108,100,45,108,105,110,117,120,45,120,56,54,45,54,52,46,115,111,46,50,0]

open ElfLoad (word)

/-- ELF64 Phdr. Here p_paddr = p_vaddr and p_filesz = p_memsz. -/
def Phdr (file : Bytes) (atByte kind flags offset va size align : Nat) : Prop :=
  word file atByte 4 = kind ∧ word file (atByte + 4) 4 = flags ∧
  word file (atByte + 8) 8 = offset ∧ word file (atByte + 16) 8 = va ∧
  word file (atByte + 24) 8 = va ∧ word file (atByte + 32) 8 = size ∧
  word file (atByte + 40) 8 = size ∧ word file (atByte + 48) 8 = align

instance (file atByte kind flags offset va size align) :
    Decidable (Phdr file atByte kind flags offset va size align) := by
  unfold Phdr
  infer_instance

def Ehdr (file : Bytes) (client : Bool) (entry : Nat) : Prop :=
  file.take 16 = [0x7f,0x45,0x4c,0x46,2,1,1,0,0,0,0,0,0,0,0,0] ∧
  word file 16 2 = (if client then 2 else 3) ∧ word file 18 2 = 62 ∧
  word file 20 4 = 1 ∧ word file 24 8 = entry ∧
  word file 32 8 = 64 ∧ word file 40 8 = 0 ∧ word file 48 4 = 0 ∧
  word file 52 2 = 64 ∧ word file 54 2 = 56 ∧ word file 56 2 = (if client then 5 else 3) ∧
  word file 58 2 = 0 ∧ word file 60 2 = 0 ∧ word file 62 2 = 0

instance (file client entry) : Decidable (Ehdr file client entry) := by
  unfold Ehdr
  infer_instance

def base (client : Bool) : Nat := if client then 0x400000 else 0

def firstLoad (client : Bool) : Nat := if client then 176 else 64

def Layout (file : Bytes) (client : Bool) (entry len dynSize : Nat) : Prop :=
  file.length ≤ 4096 ∧ len % 8 = 0 ∧ 16 ≤ dynSize ∧ dynSize % 16 = 0 ∧
  len + dynSize ≤ file.length ∧
  (if client then
    base client + 372 ≤ entry ∧ entry < base client + len ∧
    Phdr file 64 6 4 64 (base client + 64) 280 8 ∧
    Phdr file 120 3 4 344 (base client + 344) 28 1 ∧
    (file.drop 344).take 28 = interpreter
   else 232 ≤ len ∧ entry = 0) ∧
  Ehdr file client entry ∧
  Phdr file (firstLoad client) 1 5 0 (base client) len 4096 ∧
  Phdr file (firstLoad client + 56) 1 6 len (base client + 4096 + len) (file.length - len) 4096 ∧
  Phdr file (firstLoad client + 112) 2 6 len (base client + 4096 + len) dynSize 8

instance (file client entry len dynSize) : Decidable (Layout file client entry len dynSize) := by
  unfold Layout
  infer_instance

def mapped (file : Bytes) (client : Bool) (entry len dynSize : Nat) : Image :=
  let rwBase := base client + 4096 + len
  ⟨⟨base client, entry, file.take len⟩, ⟨rwBase, 0, file.drop len⟩, rwBase, dynSize⟩

def parse (file : Bytes) (isClient : Bool) : Option Image :=
  let entry := word file 24 8
  let len := word file (firstLoad isClient + 32) 8
  let dynSize := word file (firstLoad isClient + 112 + 32) 8
  if Layout file isClient entry len dynSize then some (mapped file isClient entry len dynSize)
  else none

/-- All segment sizes, addresses, flags and layout checks refer to the
    input file. In particular the split point is not supplied by a caller. -/
theorem parse_iff (file : Bytes) (client : Bool) (img : Image) :
    parse file client = some img ↔ ∃ entry len dynSize,
      Layout file client entry len dynSize ∧ img = mapped file client entry len dynSize := by
  simp only [parse, Option.ite_none_right_eq_some, Option.some.injEq]
  constructor
  · rintro ⟨valid, rfl⟩
    exact ⟨_, _, _, valid, rfl⟩
  · rintro ⟨entry, len, d, valid, rfl⟩
    obtain ⟨_, _, _, _, _, _, eh, rx, _, dyn⟩ := id valid
    rw [eh.2.2.2.2.1, rx.2.2.2.2.2.1, dyn.2.2.2.2.2.1]
    exact ⟨valid, rfl⟩

variable {file : Bytes} {client : Bool} {img : Image}

theorem small (h : parse file client = some img) :
    img.rx.bytes.length ≤ 4096 ∧ img.rx.base = (if client then 0x400000 else 0) ∧
    img.rw.base + img.rw.bytes.length ≤ img.rx.base + 8192 := by
  obtain ⟨entry, len, d, valid, rfl⟩ := (parse_iff _ _ _).mp h
  have size := valid.1
  have fit := valid.2.2.2.2.1
  simp only [mapped, List.length_take_of_le (show len ≤ file.length by omega), List.length_drop]
  exact ⟨by omega, rfl, by omega⟩

theorem file_identity (h : parse file client = some img) :
    img.rx.bytes ++ img.rw.bytes = file := by
  obtain ⟨_, len, _, _, rfl⟩ := (parse_iff _ _ _).mp h
  exact List.take_append_drop len file

theorem regions (h : parse file client = some img) :
    img.rw.base = img.rx.base + 4096 + img.rx.bytes.length ∧
    img.dyn = img.rw.base ∧ 16 ≤ img.dynSize ∧ img.dynSize % 16 = 0 ∧
    img.dynSize ≤ img.rw.bytes.length := by
  obtain ⟨entry, len, d, valid, rfl⟩ := (parse_iff _ _ _).mp h
  obtain ⟨_, _, lo, aligned, fits, _⟩ := valid
  simp only [mapped, List.length_take_of_le (show len ≤ file.length by omega), List.length_drop]
  exact ⟨trivial, trivial, lo, aligned, by omega⟩

theorem header (h : parse file client = some img) :
    Layout file client img.rx.entry img.rx.bytes.length img.dynSize := by
  obtain ⟨entry, len, d, valid, rfl⟩ := (parse_iff _ _ _).mp h
  have fit := valid.2.2.2.2.1
  simp only [mapped, List.length_take_of_le (show len ≤ file.length by omega)]
  exact valid

theorem dynamic_readable (h : parse file client = some img) :
    read img img.dyn img.dynSize = some (img.rw.bytes.take img.dynSize) := by
  obtain ⟨_, eq, _, _, fit⟩ := regions h
  rw [read, eq, if_neg (Nat.lt_irrefl _), ElfLoad.window_iff]
  simp [fit]

variable {va n : Nat} {out : Bytes}

theorem read_length (h : read img va n = some out) : out.length = n := by
  unfold read at h
  split at h <;> exact ElfLoad.window_length h

/-- The only two permitted intervals, excluding the virtual gap. -/
theorem read_iff (h : parse file client = some img) :
    read img va n = some out ↔
    ElfLoad.window img.rx va n = some out ∨ ElfLoad.window img.rw va n = some out := by
  have gap := (regions h).1
  unfold read
  split
  · refine ⟨Or.inl, ?_⟩
    rintro (a | b)
    · exact a
    · have lo := ((ElfLoad.window_iff _ _ _ _).mp b).1
      omega
  · refine ⟨Or.inr, ?_⟩
    rintro (a | b)
    · have hi := ((ElfLoad.window_iff _ _ _ _).mp a).2.1
      omega
    · exact b

def fileOffset (img : Image) (va : Nat) : Nat :=
  if va < img.rw.base then va - img.rx.base else img.rx.bytes.length + (va - img.rw.base)

theorem mapped_slice (h : parse file client = some img) (ok : read img va n = some out) :
    out = (file.drop (fileOffset img va)).take n := by
  obtain ⟨entry, len, d, valid, rfl⟩ := (parse_iff _ _ _).mp h
  have fit := valid.2.2.2.2.1
  have lenEq := List.length_take_of_le (l := file) (n := len) (by omega)
  unfold read at ok
  unfold fileOffset
  split at ok
  · rename_i rx
    rw [if_pos rx]
    obtain ⟨lo, hi, rfl⟩ := (ElfLoad.window_iff _ _ _ _).mp ok
    simp only [mapped, lenEq] at lo hi ⊢
    rw [List.drop_take, List.take_take, Nat.min_eq_left (by omega)]
  · rename_i rw
    rw [if_neg rw]
    obtain ⟨_, _, rfl⟩ := (ElfLoad.window_iff _ _ _ _).mp ok
    simp only [mapped, lenEq, List.drop_drop]

theorem mapped_byte (h : parse file client = some img) (ok : read img va n = some out)
    (i : Nat) (inside : i < n) :
    out[i]? = file[fileOffset img va + i]? ∧ out[i]? ≠ none := by
  constructor
  · rw [mapped_slice h ok, List.getElem?_take, if_pos inside, List.getElem?_drop]
  · rw [List.getElem?_eq_getElem (show i < out.length by rw [read_length ok]; exact inside)]
    simp

theorem uint_mapped (h : parse file client = some img) {value : Nat}
    (ok : uint img va n = some value) : value = word file (fileOffset img va) n := by
  cases r : read img va n with
  | none => simp [uint, r] at ok
  | some bytes =>
    rw [uint, r] at ok
    have eq := Option.some.inj (show some (littleEndian bytes) = some value from ok)
    rw [← eq, mapped_slice h r]
    rfl

end AbiLean.DsoLoad
