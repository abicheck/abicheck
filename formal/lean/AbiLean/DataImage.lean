/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataMemory
import AbiLean.ElfCall

/-!
# Data-only ELF64 mapping and initialized bytes

GNU ld emits an R segment instead of RX when no function is defined.
The writable segment can extend into the third page. The ordinary
executable and function DSO profiles are unchanged.
-/
namespace AbiLean.DataImage
open DsoLoad (Bytes littleEndian)
open GnuImage (Image Segment Raw Header Load Embedded Covers headers select rows
  TagSpec tags_iff read locate offsetOf uint slice_eq)
open DataMemory (Memory Contains)

/-- Both data profiles use the same loading conditions except for the
upper bound on the writable mapping. The original limit is three pages. -/
abbrev Layout (file : Raw) (ro rw dyn : Segment) (limit : Nat := 12288) : Prop :=
  (headers file).all GnuImage.auxiliaryOK = true ∧
  Load file ro 4 ∧ Load file rw 6 ∧ ro.offset = 0 ∧ ro.filesz = ro.memsz ∧
  64 + GnuImage.word file 56 2 * 56 ≤ ro.filesz ∧ ro.filesz ≤ rw.offset ∧
  ro.va + ro.memsz ≤ 4096 ∧ 4096 ≤ rw.va ∧ rw.va + rw.memsz ≤ limit ∧
  ro.va = 0 ∧ GnuImage.word file 24 8 = 0 ∧ select (headers file) 3 = [] ∧
  Embedded rw dyn ∧ dyn.flags = 6 ∧ dyn.align = 8 ∧ dyn.va % 8 = 0 ∧
  16 ≤ dyn.filesz ∧ dyn.filesz % 16 = 0 ∧ dyn.va + dyn.filesz ≤ 8192

def parseAt (limit : Nat) (file : Raw) : Option Image :=
  if Header file false then
    match select (headers file) 1, select (headers file) 2 with
    | [ro,rw],[d] =>
      if Layout file ro rw d limit then
        (GnuImage.decode (rows file d)).map fun tags => ⟨file,[ro,rw],tags,0⟩
      else none
    | _,_ => none
  else none

def ProfileAt (limit : Nat) (file : Raw) (img : Image) : Prop :=
  Header file false ∧ ∃ ro rw d,
    select (headers file) 1 = [ro,rw] ∧ select (headers file) 2 = [d] ∧
    Layout file ro rw d limit ∧ img.raw = file ∧ img.loads = [ro,rw] ∧ img.entry = 0 ∧
    TagSpec (rows file d) img.tags

theorem parseAt_iff (limit : Nat) (file : Raw) (img : Image) :
    parseAt limit file = some img ↔ ProfileAt limit file img := by
  constructor
  · intro h
    unfold parseAt at h
    split at h
    · rename_i head
      split at h
      · rename_i ro rw d loads dyn
        split at h
        · rename_i layout
          obtain ⟨tags,body,rfl⟩ := Option.map_eq_some.mp h
          exact ⟨head,ro,rw,d,loads,dyn,layout,rfl,rfl,rfl,(tags_iff _ _).mp body⟩
        · contradiction
      · contradiction
    · contradiction
  · cases img
    simp only [ProfileAt]
    rintro ⟨head,ro,rw,d,loads,dyn,layout,rfl,rfl,rfl,tags⟩
    simp only [parseAt,if_pos head,loads,dyn,if_pos layout,(tags_iff _ _).mpr tags]
    rfl

def parse (file : Raw) := parseAt 12288 file
def Profile (file : Raw) (img : Image) := ProfileAt 12288 file img

theorem parse_iff (file : Raw) (img : Image) : parse file = some img ↔ Profile file img :=
  parseAt_iff 12288 file img

/-- A physical byte is fetched from its file offset in the owning load.
Only file-backed addresses can supply the two data operands. -/
def byte (img : Image) : Memory := fun p => do
  let s ← locate img p 1
  img.raw[offsetOf s p]?

def Ordered (img : Image) : Prop :=
  ∃ a b, img.loads = [a,b] ∧ a.va + a.filesz ≤ b.va

variable {file : Raw} {img : Image} {p n x : Nat} {bs : Bytes} {s : Segment}

theorem ProfileAt.ordered {limit : Nat} (h : ProfileAt limit file img) : Ordered img := by
  obtain ⟨_,ro,rw,_,_,_,layout,_,loads,_⟩ := h
  obtain ⟨_,_,_,_,size,_,_,hi,lo,_⟩ := layout
  exact ⟨ro,rw,loads,by omega⟩

theorem Profile.ordered (h : Profile file img) : Ordered img := ProfileAt.ordered h

theorem ordinary {client : Bool} (h : GnuImage.Profile file client img) : Ordered img := by
  obtain ⟨_,a,b,_,_,_,layout,_,loads,_⟩ := h
  obtain ⟨_,_,_,_,size,_,_,sep,_⟩ := layout
  exact ⟨a,b,loads,by omega⟩

theorem ProfileAt.extent {limit : Nat} (front : 4096 ≤ limit)
    (h : ProfileAt limit file img) (mem : s ∈ img.loads) :
    s ∈ headers file ∧ s.kind = 1 ∧ s.va + s.memsz ≤ limit := by
  obtain ⟨_,a,b,d,ph,_,layout,_,loads,_⟩ := h
  obtain ⟨_,_,_,_,_,_,_,ha,_,hb,_⟩ := layout
  rw [loads] at mem
  have hdr : s ∈ headers file ∧ s.kind = 1 := by
    rw [← ph] at mem
    simpa [GnuImage.select] using mem
  refine ⟨hdr.1,hdr.2,?_⟩
  simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl <;> omega

theorem Profile.extent (h : Profile file img) (mem : s ∈ img.loads) :
    s ∈ headers file ∧ s.kind = 1 ∧ s.va + s.memsz ≤ 12288 :=
  ProfileAt.extent (by decide) h mem

theorem Ordered.locates (h : Ordered img) (mem : s ∈ img.loads)
    (cov : Covers img.raw s p n) : locate img p n = some s := by
  obtain ⟨a,b,loads,sep⟩ := h
  rw [locate,loads]
  rw [loads] at mem
  simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl
  · simp [cov]
  · have miss : ¬ Covers img.raw a p n := by
      intro other
      have := cov.1
      have := other.2.1
      omega
    simp [miss,cov]

theorem Ordered.bytes (h : Ordered img) (got : read img p n = some bs) :
    bs.length = n ∧ Contains (byte img) p bs ∧
    ∃ seg ∈ img.loads, Covers img.raw seg p n ∧
      ∀ i < n, byte img (p+i) = img.raw[offsetOf seg p + i]? := by
  obtain ⟨seg,found,rfl⟩ := Option.map_eq_some.mp got
  have mem := List.mem_of_find?_eq_some found
  have good := List.find?_some found
  have cov : Covers img.raw seg p n := of_decide_eq_true good
  have hit (i : Nat) (hi : i < n) :
      byte img (p+i) = img.raw[offsetOf seg p + i]? := by
    have one : Covers img.raw seg (p+i) 1 := by
      obtain ⟨_,_,_,_⟩ := cov
      exact ⟨by omega,by omega,by omega,by omega⟩
    have eq : offsetOf seg (p+i) = offsetOf seg p+i := by
      have := cov.1
      unfold offsetOf
      omega
    simp [byte,h.locates mem one,eq]
  have bounded : offsetOf seg p + n ≤ img.raw.size := by
    obtain ⟨_,_,_,_⟩ := cov
    unfold offsetOf
    omega
  have len : (GnuImage.slice img.raw (offsetOf seg p) n).length = n := by
    rw [slice_eq,List.length_take,List.length_drop,Array.length_toList]
    omega
  refine ⟨len,?_,seg,mem,cov,hit⟩
  intro i lt
  rw [len] at lt
  have size : offsetOf seg p + i < img.raw.size := by omega
  rw [hit i lt,slice_eq,List.getElem?_take,if_pos lt,List.getElem?_drop,
    Array.getElem?_eq_getElem size,List.getElem?_eq_getElem (by simpa using size),
    Array.getElem_toList size]

theorem Ordered.uint (h : Ordered img) (val : GnuImage.uint img p n = some x) :
    DataMemory.load (byte img) p n = some x ∧ x < 256^n := by
  obtain ⟨bs,raw,rfl⟩ := Option.map_eq_some.mp val
  obtain ⟨len,mem,_⟩ := h.bytes raw
  rw [← len]
  exact ⟨mem.load_eq,DataMemory.load_bound bs⟩

theorem Ordered.word (h : Ordered img) (val : ElfCall.word (read img) p = some x) :
    DataMemory.load (byte img) p 4 = some x ∧ x < 2^32 := by
  obtain ⟨bs,raw,eq⟩ := Option.bind_eq_some.mp val
  have len := (h.bytes raw).1
  have same : GnuImage.uint img p 4 = some x := by
    rw [GnuImage.uint,raw]
    match bs with
    | [a,b,c,d] => simpa [SysvAccessProjection.load32,littleEndian] using eq
    | [] | [_] | [_,_] | [_,_,_] | _::_::_::_::_::_ => simp at len
  exact h.uint same

end AbiLean.DataImage
