/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataImage

/-!
# Initialized and zero-filled bytes of a four-page data provider

A PT_LOAD contributes its file bytes followed by zeros up to p_memsz.
Reads in the page padding beyond p_memsz are outside the model. Metadata
still uses the file-backed reads of GnuImage.
-/
namespace AbiLean.PageImage
open GnuImage (Image Raw Segment offsetOf headers)
open DataMemory (Memory load)

abbrev Layout (file : Raw) (ro rw dyn : Segment) :=
  DataImage.Layout file ro rw dyn 16384

def parse (file : Raw) := DataImage.parseAt 16384 file
def Profile (file : Raw) (img : Image) := DataImage.ProfileAt 16384 file img

theorem parse_iff (file : Raw) (img : Image) : parse file = some img ↔ Profile file img :=
  DataImage.parseAt_iff 16384 file img

/-- Fixed-width data operands need space in memory, including the BSS. -/
abbrev Writable (i : Image) (p n : Nat) : Prop :=
  ∃ s ∈ i.loads, s.flags = 6 ∧ s.va ≤ p ∧ p+n ≤ s.va+s.memsz

private def segment (i : Image) (p : Nat) :=
  i.loads.find? (fun s => decide (s.va ≤ p ∧ p < s.va+s.memsz))

def byte (i : Image) : Memory := fun p => do
  let s ← segment i p
  if p < s.va+s.filesz then i.raw[offsetOf s p]? else some 0

/-- Independent of the order or algorithm used for finding a segment. -/
def Source (i : Image) (p : Nat) (v : UInt8) : Prop :=
  ∃ s ∈ i.loads,
    (s.va ≤ p ∧ p < s.va+s.filesz ∧ i.raw[offsetOf s p]? = some v) ∨
    (s.va+s.filesz ≤ p ∧ p < s.va+s.memsz ∧ v = 0)

variable {file : Raw} {i : Image} {s : Segment} {p n x : Nat} {v : UInt8}

theorem of_data (ok : DataImage.Profile file i) : Profile file i := by
  obtain ⟨head,a,b,d,loads,dyn,layout,rest⟩ := ok
  obtain ⟨aux,ra,wb,off,sz,first,sep,hi,lo,last,tail⟩ := layout
  exact ⟨head,a,b,d,loads,dyn,⟨aux,ra,wb,off,sz,first,sep,hi,lo,by omega,tail⟩,rest⟩

theorem Profile.ordered (ok : Profile file i) : DataImage.Ordered i :=
  DataImage.ProfileAt.ordered ok

theorem Profile.extent (ok : Profile file i) (mem : s ∈ i.loads) :
    s ∈ headers file ∧ s.kind = 1 ∧ s.va+s.memsz ≤ 16384 :=
  DataImage.ProfileAt.extent (by decide) ok mem

theorem Profile.limits (ok : Profile file i) (mem : s ∈ i.loads) :
    s.filesz ≤ s.memsz ∧ s.offset+s.filesz ≤ i.raw.size := by
  obtain ⟨_,a,b,_,_,_,⟨_,ra,wb,_⟩,raw,loads,_⟩ := ok
  obtain ⟨_,_,_,_,ha,_,fa⟩ := ra
  obtain ⟨_,_,_,_,hb,_,fb⟩ := wb
  rw [raw]
  rw [loads] at mem
  simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl
  · exact ⟨ha,fa⟩
  · exact ⟨hb,fb⟩

private theorem selected (ok : Profile file i) (mem : s ∈ i.loads)
    (lo : s.va ≤ p) (hi : p < s.va+s.memsz) : segment i p = some s := by
  obtain ⟨_,a,b,_,_,_,⟨_,_,_,_,_,_,_,top,bot,_⟩,_,loads,_⟩ := ok
  rw [segment,loads]
  rw [loads] at mem
  simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl
  · simp [lo,hi]
  · have out : ¬ p < a.va+a.memsz := by omega
    simp [lo,hi,out]

theorem Profile.byte_iff (ok : Profile file i) : byte i p = some v ↔ Source i p v := by
  constructor
  · intro hit
    obtain ⟨s,found,which⟩ := Option.bind_eq_some.mp hit
    have good := List.find?_some found
    have range : s.va ≤ p ∧ p < s.va+s.memsz :=
      of_decide_eq_true good
    refine ⟨s,List.mem_of_find?_eq_some found,?_⟩
    split at which
    · exact .inl ⟨range.1,by assumption,which⟩
    · exact .inr ⟨by omega,range.2,(Option.some.inj which).symm⟩
  · rintro ⟨s,mem,source⟩
    have sz := (ok.limits mem).1
    rcases source with ⟨lo,hi,raw⟩ | ⟨lo,hi,rfl⟩
    · simp [byte,selected ok mem lo (by omega),hi,raw]
    · simp [byte,selected ok mem (by omega) hi,Nat.not_lt.mpr lo]

theorem Profile.in_load (ok : Profile file i) (mem : s ∈ i.loads)
    (lo : s.va ≤ p) (hi : p < s.va+s.memsz) : byte i p ≠ none := by
  obtain ⟨_,endFile⟩ := ok.limits mem
  by_cases fileByte : p < s.va+s.filesz
  · have off : offsetOf s p < i.raw.size := by unfold offsetOf; omega
    simp [byte,selected ok mem lo hi,fileByte,Array.getElem?_eq_getElem off]
  · simp [byte,selected ok mem lo hi,fileByte]

theorem Profile.mapped (ok : Profile file i) (range : Writable i p n) :
    ∀ k < n, byte i (p+k) ≠ none := by
  obtain ⟨s,mem,_,lo,hi⟩ := range
  intro k lt
  exact ok.in_load mem (by omega) (by omega)

theorem Profile.bound (ok : Profile file i) (hit : byte i p ≠ none) : p < 16384 := by
  cases found : segment i p with
  | none => simp [byte,found] at hit
  | some s =>
    have good := List.find?_some found
    have range : s.va ≤ p ∧ p < s.va+s.memsz :=
      of_decide_eq_true good
    exact Nat.lt_of_lt_of_le range.2 (ok.extent (List.mem_of_find?_eq_some found)).2.2

theorem Profile.writable (ok : Profile file i) (inside : GnuImage.writable i p n = true) :
    Writable i p n := by
  cases loc : GnuImage.locate i p n with
  | none => simp [GnuImage.writable,loc] at inside
  | some s =>
    have mem := List.mem_of_find?_eq_some loc
    have good := List.find?_some loc
    have cov : GnuImage.Covers i.raw s p n := of_decide_eq_true good
    have sz := (ok.limits mem).1
    exact ⟨s,mem,by simpa [GnuImage.writable,loc] using inside,cov.1,by
      have := cov.2.2.1
      omega⟩

/-- The extension agrees with the old byte map wherever that map had a value. -/
theorem Profile.file_byte (ok : Profile file i) (old : DataImage.byte i p = some v) :
    byte i p = some v := by
  obtain ⟨s,loc,hit⟩ := Option.bind_eq_some.mp old
  have good := List.find?_some loc
  have cov : GnuImage.Covers i.raw s p 1 := of_decide_eq_true good
  exact ok.byte_iff.mpr ⟨s,List.mem_of_find?_eq_some loc,.inl ⟨cov.1,cov.2.1,hit⟩⟩

theorem Profile.word (ok : Profile file i)
    (old : ElfCall.word (GnuImage.read i) p = some x) :
    load (byte i) p 4 = some x := by
  refine Eq.trans (DataMemory.load_same ?_) (ok.ordered.word old).1
  obtain ⟨bs,got,_⟩ := Option.bind_eq_some.mp old
  obtain ⟨len,contents,_⟩ := ok.ordered.bytes got
  intro k lt
  have fit : k < bs.length := by omega
  have was := (contents k fit).trans (List.getElem?_eq_getElem fit)
  exact (ok.file_byte was).trans was.symm

end AbiLean.PageImage
