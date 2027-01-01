/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataImage
import AbiLean.RecordBytes

/-!
# A GLOB_DAT store and a load from the same address space

The data DSO has a read-only PT_LOAD at VA zero. Its first 4096-byte
private file mapping is readable, even where the segment and its
symbol have ended. This page assumption is explicit. A byte being
readable does not imply it belongs to the C or C++ object.
-/
namespace AbiLean.ExportMemory
open DsoLoad (Bytes littleEndian)
open DataMemory (Memory Contains load write)
open GnuImage (Raw Image)

def Placed (base : Nat) :=
  0x402000 ≤ base ∧ base % 4096 = 0 ∧ base + 12288 ≤ 2^47

theorem sample : Placed 0x500000 := by unfold Placed; decide +kernel

/-- Only instruction, relocation and first-page operands are observed. -/
def initial (app lib : Image) (base : Nat) : Memory := fun a =>
  if a < base then DataImage.byte app a
  else if a < base + 4096 then lib.raw[a-base]?
  else DataImage.byte lib (a-base)

def patched (app lib : Image) (base got address : Nat) :=
  write (initial app lib base) got (base + address)

def words (mem : Memory) : DsoCall.Words := fun a => load mem a 8
def ints (mem : Memory) : DsoCall.Words := fun a => load mem a 4

variable {app lib : Image} {file : Raw} {base got address size disp : Nat} {bs : Bytes}

theorem relocated (placed : Placed base) (addr : address < 4096) :
    words (patched app lib base got address) got = some (base+address) := by
  obtain ⟨_,_,hi⟩ := placed
  exact DataMemory.load_write _ _ (by omega)

theorem untouched (app lib : Image) (base got address p : Nat)
    (out : p < got ∨ got + 8 ≤ p) :
    patched app lib base got address p = initial app lib base p :=
  DataMemory.unchanged _ _ out

theorem code (placed : Placed base) (slot : 0x401000 ≤ got) (p : Nat)
    (before : p < 0x401000) :
    patched app lib base got address p = DataImage.byte app p := by
  rw [untouched _ _ _ _ _ _ (by omega),initial,if_pos (by have := placed.1; omega)]

theorem page (placed : Placed base) (slot : got + 8 ≤ 0x402000)
    (p : Nat) (inside : p < 4096) :
    patched app lib base got address (base+p) = lib.raw[p]? := by
  have := placed.1
  rw [untouched _ _ _ _ _ _ (by omega),initial,if_neg (by omega),if_pos (by omega),
    Nat.add_sub_cancel_left]

/-- In the first page an admitted file interval comes from the first
read-only load, with identical file and virtual offsets. -/
theorem origin (profile : DataImage.Profile file lib) (first : address < 4096)
    (read : GnuImage.read lib address size = some bs) :
    bs.length = size ∧ address + size ≤ 4096 ∧
    ∀ k < size, bs[k]? = lib.raw[address+k]? := by
  obtain ⟨len,contains,s,member,fit,physical⟩ := profile.ordered.bytes read
  obtain ⟨_,ro,rw,_,_,_,layout,_,loads,_⟩ := profile
  obtain ⟨_,_,_,start,same,_,_,finish,after,_,zero,_⟩ := layout
  rw [loads] at member
  rcases List.mem_cons.mp member with rfl | later
  · obtain ⟨_,_,endAt,_⟩ := fit
    refine ⟨len,by omega,?_⟩
    intro k hk
    have off : GnuImage.offsetOf s address = address := by
      simp [GnuImage.offsetOf,start,zero]
    rw [← contains k (by omega),physical k hk,off]
  · have eq := List.mem_singleton.mp later
    subst s
    have := fit.1
    omega

theorem object (placed : Placed base) (slot : got + 8 ≤ 0x402000)
    (profile : DataImage.Profile file lib) (first : address < 4096)
    (read : GnuImage.read lib address size = some bs) :
    Contains (patched app lib base got address) (base+address) bs := by
  obtain ⟨len,last,physical⟩ := origin profile first read
  intro k hk
  rw [Nat.add_assoc,page placed slot _ (by omega),physical k (by omega)]

theorem subload {mem : Memory} {start : Nat} (contents : Contains mem start bs)
    (fit : disp + 4 ≤ bs.length) :
    ints mem (start+disp) = RecordBytes.load bs disp := by
  have sub : Contains mem (start+disp) ((bs.drop disp).take 4) := by
    intro i hi
    have lt : i < 4 := by rw [List.length_take] at hi; omega
    rw [Nat.add_assoc,contents _ (by omega),List.getElem?_take,if_pos lt,List.getElem?_drop]
  have eq := sub.load_eq
  rw [List.length_take_of_le (by rw [List.length_drop]; omega)] at eq
  rw [ints,RecordBytes.load,if_pos fit,eq]

def pageValue (file : Raw) (atByte : Nat) :=
  littleEndian (GnuImage.slice file atByte 4)

theorem physical (placed : Placed base) (slot : got + 8 ≤ 0x402000)
    (full : 4096 ≤ lib.raw.size) (fit : address + disp + 4 ≤ 4096) :
    ints (patched app lib base got address) (base+address+disp) =
      some (pageValue lib.raw (address+disp)) := by
  have within : address + disp + 4 ≤ lib.raw.toList.length := by
    rw [Array.length_toList]; omega
  have contents : Contains (patched app lib base got address) (base+address+disp)
      ((lib.raw.toList.drop (address+disp)).take 4) := by
    intro i hi
    have lt : i < 4 := by rw [List.length_take] at hi; omega
    have safe : address + disp + i < lib.raw.size := by omega
    rw [show base+address+disp+i = base+(address+disp+i) by omega,
      page placed slot _ (by omega),List.getElem?_take,if_pos lt,List.getElem?_drop,
      Array.getElem?_eq_getElem safe,List.getElem?_eq_getElem (by simpa using safe),
      Array.getElem_toList safe]
  have eq := contents.load_eq
  rw [List.length_take_of_le (by rw [List.length_drop]; omega)] at eq
  rw [ints,eq,pageValue,GnuImage.slice_eq]

end AbiLean.ExportMemory
