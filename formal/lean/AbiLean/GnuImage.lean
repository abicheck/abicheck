/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoLoad

/-!
# GNU ld ELF64 mappings and dynamic records

A Linux x86-64 profile for the section-independent loading view of the
noseparate-code linker output. Relative addresses in a DSO are link-time
VAs. Reads expose initialized file bytes, without implicit BSS or page
padding. Write permissions describe the load before GNU_RELRO sealing.
-/
namespace AbiLean.GnuImage
open DsoLoad (Bytes)

abbrev Raw := Array UInt8
abbrev Tag := Nat × Nat

structure Segment where
  kind : Nat
  flags : Nat
  offset : Nat
  va : Nat
  filesz : Nat
  memsz : Nat
  align : Nat
  deriving Repr, DecidableEq

structure Image where
  raw : Raw
  loads : List Segment
  tags : List Tag
  entry : Nat
  deriving Repr, DecidableEq

/-- Share shorter offsets during kernel reduction of adjacent fields. -/
def suffix (file : Raw) : Nat → Bytes
  | 0 => file.toList
  | n+1 => (suffix file n).tail

theorem suffix_eq (file : Raw) (off : Nat) : suffix file off = file.toList.drop off := by
  induction off with
  | zero => simp [suffix]
  | succ n ih => simp [suffix,ih,List.tail_drop]

def slice (file : Raw) (off n : Nat) : Bytes := (suffix file off).take n

/-- Compiled reads copy only the requested array interval. The kernel
uses the definition above, with the same result for all bounds. -/
def extractSlice (file : Raw) (off n : Nat) : Bytes := (file.extract off (off+n)).toList

@[csimp] theorem slice_fast : @slice = @extractSlice := by
  funext file off n
  rw [slice, suffix_eq, extractSlice, Array.toList_extract, Nat.add_sub_cancel_left]

def word (file : Raw) (off n : Nat) : Nat := DsoLoad.littleEndian (slice file off n)

def offsetOf (s : Segment) (addr : Nat) : Nat := s.offset + (addr - s.va)

abbrev Covers (file : Raw) (s : Segment) (addr count : Nat) : Prop :=
  s.va ≤ addr ∧ addr < s.va + s.filesz ∧ addr + count ≤ s.va + s.filesz ∧
  s.offset + s.filesz ≤ file.size

def locate (img : Image) (addr count : Nat) : Option Segment :=
  img.loads.find? (fun s => decide (Covers img.raw s addr count))

def read (img : Image) (addr count : Nat) : Option Bytes :=
  (locate img addr count).map fun s => slice img.raw (offsetOf s addr) count

def uint (img : Image) (addr width : Nat) : Option Nat :=
  (read img addr width).map DsoLoad.littleEndian

def executable (img : Image) (addr count : Nat) : Bool :=
  (locate img addr count).any (fun s => s.flags == 5)

def writable (img : Image) (addr count : Nat) : Bool :=
  (locate img addr count).any (fun s => s.flags == 6)

def segmentAt (file : Raw) (index : Nat) : Segment :=
  let p := 64 + index * 56
  ⟨word file p 4,word file (p+4) 4,word file (p+8) 8,word file (p+16) 8,
   word file (p+32) 8,word file (p+40) 8,word file (p+48) 8⟩

def headers (file : Raw) : List Segment :=
  (List.range (word file 56 2)).map (segmentAt file)

def select (ph : List Segment) (kind : Nat) : List Segment :=
  ph.filter (fun s => s.kind == kind)

/-- Standard ELF64 header and program header array starting at 64.
Section headers and physical addresses do not participate in this view. -/
abbrev Header (file : Raw) (client : Bool) : Prop :=
  64 ≤ file.size ∧
  slice file 0 7 = [0x7f,0x45,0x4c,0x46,2,1,1] ∧
  (word file 7 1 = 0 ∨ word file 7 1 = 3) ∧ word file 8 8 = 0 ∧
  word file 16 2 = (if client then 2 else 3) ∧
  word file 18 2 = 62 ∧ word file 20 4 = 1 ∧ word file 32 8 = 64 ∧
  word file 48 4 = 0 ∧ word file 52 2 = 64 ∧ word file 54 2 = 56 ∧
  3 ≤ word file 56 2 ∧ word file 56 2 ≤ 64 ∧ 64 + word file 56 2 * 56 ≤ file.size

abbrev Load (file : Raw) (s : Segment) (flags : Nat) : Prop :=
  s.flags = flags ∧ s.align = 4096 ∧ s.va % 4096 = s.offset % 4096 ∧
  0 < s.filesz ∧ s.filesz ≤ s.memsz ∧ s.va + s.memsz ≤ 2^47 ∧
  s.offset + s.filesz ≤ file.size

abbrev Embedded (parent part : Segment) : Prop :=
  parent.offset ≤ part.offset ∧ part.offset + part.filesz ≤ parent.offset + parent.filesz ∧
  part.va = parent.va + (part.offset - parent.offset) ∧ part.memsz = part.filesz

def interpreterOK (file : Raw) (rx : Segment) (client : Bool) (xs : List Segment) : Bool :=
  match client, xs with
  | false, [] => true
  | true, [i] => decide (Embedded rx i ∧ i.flags = 4 ∧ i.filesz = 28 ∧
      slice file i.offset 28 = DsoLoad.interpreter)
  | _, _ => false

/-- GNU_STACK, GNU_RELRO, GNU_EH_FRAME, GNU_PROPERTY, NOTE and PHDR
are auxiliary. This profile has no PT_TLS or other loading mechanism. -/
def auxiliaryOK (s : Segment) : Bool :=
  [1,2,3,4,6,0x6474e550,0x6474e551,0x6474e552,0x6474e553].contains s.kind

abbrev Layout (file : Raw) (client : Bool) (ph : List Segment) (rx rw dyn : Segment) : Prop :=
  ph.all auxiliaryOK = true ∧
  Load file rx 5 ∧ Load file rw 6 ∧ rx.offset = 0 ∧ rx.filesz = rx.memsz ∧
  64 + word file 56 2 * 56 ≤ rx.filesz ∧ rx.filesz ≤ rw.offset ∧
  rx.va + rx.memsz ≤ rw.va - rw.va % 4096 ∧
  (if client then
      65536 ≤ rx.va ∧ Covers file rx (word file 24 8) 1
   else rx.va = 0 ∧ word file 24 8 = 0) ∧
  interpreterOK file rx client (select ph 3) = true ∧
  Embedded rw dyn ∧ dyn.flags = 6 ∧ dyn.align = 8 ∧ dyn.va % 8 = 0 ∧
  16 ≤ dyn.filesz ∧ dyn.filesz % 16 = 0

def tagAt (file : Raw) (dyn : Segment) (index : Nat) : Tag :=
  let off := dyn.offset + index * 16
  (word file off 8, word file (off+8) 8)

def rows (file : Raw) (dyn : Segment) : List Tag :=
  (List.range (dyn.filesz / 16)).map (tagAt file dyn)

/-- Stop at the first DT_NULL and accept only zero-filled trailing records.
Keep the non-null tags in order, including repeated DT_NEEDED entries. -/
def decode (xs : List Tag) : Option (List Tag) :=
  let active := fun (t : Tag) => t.1 != 0
  let tail := xs.dropWhile active
  if tail ≠ [] ∧ tail.all (· == (0,0)) = true then some (xs.takeWhile active) else none

def parse (file : Raw) (client : Bool) : Option Image :=
  if Header file client then
    let ph := headers file
    match select ph 1, select ph 2 with
    | [rx,rw],[d] =>
      if Layout file client ph rx rw d then
        (decode (rows file d)).map fun tags => ⟨file,[rx,rw],tags,word file 24 8⟩
      else none
    | _,_ => none
  else none

/-- All useful rows precede one mandatory null record. Only zero-valued
records may follow it. In particular two identical NEEDED rows survive. -/
def TagSpec (xs tags : List Tag) : Prop :=
  (∀ t ∈ tags, t.1 ≠ 0) ∧
  ∃ pad, xs = tags ++ (0,0) :: pad ∧ ∀ t ∈ pad, t = (0,0)

private theorem active_prefix (xs : List Tag) :
    ∀ t ∈ xs.takeWhile (fun t => t.1 != 0), t.1 ≠ 0 := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    rw [List.takeWhile_cons]
    split
    · rename_i h
      intro t mem
      rcases List.mem_cons.mp mem with rfl | later
      · simpa using h
      · exact ih t later
    · simp

theorem tags_iff (xs tags : List Tag) : decode xs = some tags ↔ TagSpec xs tags := by
  let p := fun (t : Tag) => t.1 != 0
  constructor
  · intro accepted
    obtain ⟨⟨nonempty,zeros⟩,eq⟩ := Option.ite_none_right_eq_some.mp accepted
    cases eq
    refine ⟨active_prefix xs,?_⟩
    generalize h : List.dropWhile p xs = suffix
    have split := List.takeWhile_append_dropWhile p xs
    change xs.dropWhile p ≠ [] at nonempty
    change (xs.dropWhile p).all (· == (0,0)) = true at zeros
    rw [h] at nonempty zeros split
    cases suffix with
    | nil => contradiction
    | cons first rest =>
      have all : ∀ t ∈ first :: rest, t = (0,0) := by simpa using zeros
      have head := all first (by simp)
      refine ⟨rest,?_, fun t mem => all t (List.mem_cons_of_mem _ mem)⟩
      rw [head] at split
      exact split.symm
  · rintro ⟨active, pad, rfl, zeros⟩
    have h : ∀ t ∈ tags, p t = true := fun t mem => by simpa [p] using active t mem
    change (if (tags ++ (0,0) :: pad).dropWhile p ≠ [] ∧
        ((tags ++ (0,0) :: pad).dropWhile p).all (· == (0,0)) = true
      then some ((tags ++ (0,0) :: pad).takeWhile p) else none) = some tags
    rw [List.takeWhile_append_of_pos h, List.dropWhile_append_of_pos h]
    simp [p, List.all_eq_true]
    exact fun a b mem => Prod.mk.inj (zeros (a,b) mem)

/-- Declarative domain for this profile. A file must describe two load
segments in order, one embedded dynamic segment and the exact active rows. -/
def Profile (file : Raw) (client : Bool) (img : Image) : Prop :=
  Header file client ∧ ∃ rx rw d,
    select (headers file) 1 = [rx,rw] ∧ select (headers file) 2 = [d] ∧
    Layout file client (headers file) rx rw d ∧
    img.raw = file ∧ img.loads = [rx,rw] ∧ img.entry = word file 24 8 ∧
    TagSpec (rows file d) img.tags

theorem parse_iff (file : Raw) (client : Bool) (img : Image) :
    parse file client = some img ↔ Profile file client img := by
  constructor
  · intro result
    unfold parse at result
    split at result
    · rename_i head
      simp only at result
      split at result
      · rename_i rx rw d loads dyn
        split at result
        · rename_i layout
          obtain ⟨tags,body,rfl⟩ := Option.map_eq_some.mp result
          exact ⟨head,rx,rw,d,loads,dyn,layout,rfl,rfl,rfl,(tags_iff _ _).mp body⟩
        · contradiction
      · contradiction
    · contradiction
  · cases img
    simp only [Profile]
    rintro ⟨head,rx,rw,d,loads,dyn,layout,rfl,rfl,rfl,tags⟩
    simp only [parse, if_pos head, loads, dyn, if_pos layout, (tags_iff _ _).mpr tags]
    rfl

/-- A file slice has the same byte order as the corresponding list interval. -/
theorem slice_eq (file : Raw) (off n : Nat) :
    slice file off n = (file.toList.drop off).take n := by
  rw [slice, suffix_eq]

variable {file : Raw} {client : Bool} {img : Image}

theorem Profile.raw_eq (h : Profile file client img) : img.raw = file := by
  obtain ⟨_,_,_,_,_,_,_,raw,_⟩ := h
  exact raw

/-- A lookup cannot conceal an overlapping segment by taking the first hit. -/
theorem locate_iff (h : Profile file client img) (addr count : Nat) (s : Segment) :
    locate img addr count = some s ↔ s ∈ img.loads ∧ Covers file s addr count := by
  obtain ⟨_,rx,rw,_,_,_,valid,raw,loads,_⟩ := h
  have ordered : rx.va + rx.filesz ≤ rw.va := by
    obtain ⟨_,_,_,_,size,_,_,sep,_⟩ := valid
    omega
  constructor
  · intro found
    refine ⟨List.mem_of_find?_eq_some found, ?_⟩
    rw [← raw]
    have ok := List.find?_some found
    exact of_decide_eq_true ok
  · rintro ⟨mem,hit⟩
    unfold locate
    rw [loads, raw]
    rw [loads] at mem
    simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with eq | eq <;> subst s
    · simp [hit]
    · have miss : ¬ Covers file rx addr count := by
        intro other
        have := hit.1
        have := other.2.1
        omega
      simp [miss,hit]

theorem read_iff (h : Profile file client img) (addr count : Nat) (out : Bytes) :
    read img addr count = some out ↔
      ∃ s ∈ img.loads, Covers file s addr count ∧
        out = (file.toList.drop (offsetOf s addr)).take count := by
  constructor
  · intro result
    obtain ⟨s,found,rfl⟩ := Option.map_eq_some.mp result
    obtain ⟨mem,hit⟩ := (locate_iff h _ _ _).mp found
    exact ⟨s,mem,hit,by rw [h.raw_eq, slice_eq]⟩
  · rintro ⟨s,mem,hit,rfl⟩
    rw [read, (locate_iff h _ _ _).mpr ⟨mem,hit⟩]
    simp only [Option.map, h.raw_eq, slice_eq]

theorem read_bytes (h : Profile file client img) {addr count : Nat} {out : Bytes}
    (ok : read img addr count = some out) :
    out.length = count ∧ ∃ s ∈ img.loads, Covers file s addr count ∧
      ∀ i < count, out[i]? = file[offsetOf s addr + i]? := by
  obtain ⟨s,mem,hit,rfl⟩ := (read_iff h _ _ _).mp ok
  have bounded : offsetOf s addr + count ≤ file.size := by
    unfold offsetOf
    obtain ⟨_,_,_,_⟩ := hit
    omega
  constructor
  · apply List.length_take_of_le
    rw [List.length_drop, Array.length_toList]
    omega
  · refine ⟨s,mem,hit,?_⟩
    intro i inside
    have good : offsetOf s addr + i < file.size := by omega
    rw [List.getElem?_take, if_pos inside, List.getElem?_drop,
        Array.getElem?_eq_getElem good, List.getElem?_eq_getElem (by simpa using good),
        Array.getElem_toList good]

theorem uint_iff (h : Profile file client img) (addr count out : Nat) :
    uint img addr count = some out ↔
      ∃ s ∈ img.loads, Covers file s addr count ∧ out = word file (offsetOf s addr) count := by
  constructor
  · intro result
    obtain ⟨bs,got,rfl⟩ := Option.map_eq_some.mp result
    obtain ⟨s,mem,hit,rfl⟩ := (read_iff h _ _ _).mp got
    exact ⟨s,mem,hit,by rw [word,slice_eq]⟩
  · rintro ⟨s,mem,hit,rfl⟩
    rw [uint, read, (locate_iff h _ _ _).mpr ⟨mem,hit⟩]
    simp only [Option.map,h.raw_eq,word]

/-- Embedded PT_DYNAMIC fields are read at the same file offsets through
the RW mapping as through their own program header. -/
theorem dynamic_word (h : Profile file client img) {d : Segment}
    (dyn : select (headers file) 2 = [d]) (disp n : Nat)
    (positive : 0 < n) (fit : disp + n ≤ d.filesz) :
    uint img (d.va + disp) n = some (word file (d.offset + disp) n) := by
  apply (uint_iff h _ _ _).mpr
  obtain ⟨_,_,rw,other,_,ds,layout,_,loads,_⟩ := h
  have same := (List.cons.inj (ds.symm.trans dyn)).1
  subst other
  obtain ⟨_,_,load,_,_,_,_,_,_,_,embedded,_⟩ := layout
  obtain ⟨_,_,_,_,_,_,bound⟩ := load
  obtain ⟨start,finish,address,_⟩ := embedded
  refine ⟨rw,by simp [loads],⟨by omega,by omega,by omega,bound⟩,?_⟩
  rw [show offsetOf rw (d.va + disp) = d.offset + disp by unfold offsetOf; omega]

/-- Every retained tag has its original row index in the unique dynamic
segment. Both words agree with the file and with mapped virtual reads. -/
theorem tag_bytes (h : Profile file client img) {i : Nat} (hi : i < img.tags.length) :
    ∃ d, select (headers file) 2 = [d] ∧ i < d.filesz / 16 ∧
      img.tags[i] = tagAt file d i ∧
      uint img (d.va + i * 16) 8 = some img.tags[i].1 ∧
      uint img (d.va + i * 16 + 8) 8 = some img.tags[i].2 := by
  have p := h
  obtain ⟨_,_,_,d,_,ds,_,_,_,_,_,pad,eq,_⟩ := h
  have len := congrArg List.length eq
  simp only [rows,List.length_map,List.length_range,List.length_append,List.length_cons] at len
  have bound : i < d.filesz / 16 := by omega
  have same : img.tags[i] = tagAt file d i := by
    have item : img.tags[i]? = some (tagAt file d i) := by
      rw [← List.getElem?_append_left (l₂ := (0,0)::pad) hi, ← eq, rows,
        List.getElem?_map, List.getElem?_range bound]
      rfl
    rw [List.getElem?_eq_getElem hi] at item
    exact Option.some.inj item
  refine ⟨d,ds,bound,same,?_⟩
  rw [same]
  constructor
  · exact dynamic_word p ds (i * 16) 8 (by decide) (by omega)
  · simpa only [tagAt, Nat.add_assoc] using
      dynamic_word p ds (i * 16 + 8) 8 (by decide) (by omega)

private theorem flags_iff (h : Profile file client img) (addr count flags : Nat) :
    (locate img addr count).any (fun s => s.flags == flags) = true ↔
      ∃ s ∈ img.loads, Covers file s addr count ∧ s.flags = flags := by
  constructor
  · cases found : locate img addr count with
    | none => simp
    | some s =>
      intro ok
      obtain ⟨mem,hit⟩ := (locate_iff h _ _ _).mp found
      exact ⟨s,mem,hit,by simpa using ok⟩
  · rintro ⟨s,mem,hit,mode⟩
    rw [(locate_iff h _ _ _).mpr ⟨mem,hit⟩]
    simp [mode]

theorem executable_iff (h : Profile file client img) (addr count : Nat) :
    executable img addr count = true ↔
      ∃ s ∈ img.loads, Covers file s addr count ∧ s.flags = 5 :=
  flags_iff h addr count 5

theorem writable_iff (h : Profile file client img) (addr count : Nat) :
    writable img addr count = true ↔
      ∃ s ∈ img.loads, Covers file s addr count ∧ s.flags = 6 :=
  flags_iff h addr count 6

end AbiLean.GnuImage
