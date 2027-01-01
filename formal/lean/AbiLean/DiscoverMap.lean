/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageImage
import AbiLean.DataPrefix

/-!
# Link-map geometry for the reader and data shared objects

The first load maps offset zero at link VA zero. In the absence of an
explicit PT_PHDR, the program header table is reached through that load.
The span ends at the last load's memory end, including any zero fill and
excluding page padding. It is not a count of the file-backed bytes.

This check only consumes the ELF header and program header array. The
dynamic array contents and symbol lookup are separate obligations.
-/
namespace AbiLean.DiscoverMap
open GnuImage (Raw Image Segment Header Embedded Covers headers select read word slice offsetOf)

structure Layout where
  dynamic : Nat
  entry : Nat
  phdr : Nat
  phnum : Nat
  size : Nat
  deriving Repr, DecidableEq

abbrev Shape (raw : Raw) (ro rw d : Segment) :=
  GnuImage.Layout raw false (headers raw) ro rw d ∨ PageImage.Layout raw ro rw d

instance (raw ro rw d) : Decidable (Shape raw ro rw d) := by
  haveI : Decidable (GnuImage.Layout raw false (headers raw) ro rw d) := inferInstance
  haveI : Decidable (PageImage.Layout raw ro rw d) := inferInstance
  unfold Shape
  infer_instance

def decode (raw : Raw) : Option Layout :=
  if Header raw false then
    let ph := headers raw
    match select ph 1, select ph 2, select ph 6 with
    | [ro,rw],[d],[] =>
      if Shape raw ro rw d then
        some ⟨d.va,word raw 24 8,word raw 32 8,word raw 56 2,rw.va+rw.memsz⟩
      else none
    | _,_,_ => none
  else none

/-- The least upper bound of the exclusive ends of all PT_LOADs. -/
def Span (raw : Raw) (size : Nat) :=
  (∀ s ∈ select (headers raw) 1, s.va+s.memsz ≤ size) ∧
  ∃ s ∈ select (headers raw) 1, size = s.va+s.memsz

def Geometry (raw : Raw) (l : Layout) :=
  Header raw false ∧ select (headers raw) 6 = [] ∧
  (∃ ro rw d, select (headers raw) 1 = [ro,rw] ∧ select (headers raw) 2 = [d] ∧
    Shape raw ro rw d ∧ l.dynamic = d.va) ∧
  l.entry = word raw 24 8 ∧ l.phdr = word raw 32 8 ∧
  l.phnum = (headers raw).length ∧ Span raw l.size

variable {raw other : Raw} {ro rw d : Segment} {i : Image} {l : Layout} {bias cut : Nat}

private theorem facts (ok : Shape raw ro rw d) :
    ro.va = 0 ∧ ro.offset = 0 ∧ ro.filesz = ro.memsz ∧
    64 + word raw 56 2 * 56 ≤ ro.filesz ∧ ro.offset+ro.filesz ≤ raw.size ∧
    ro.va+ro.memsz ≤ rw.va ∧ rw.filesz ≤ rw.memsz ∧ rw.offset+rw.filesz ≤ raw.size ∧
    rw.va+rw.memsz ≤ 2^47 ∧ Embedded rw d ∧ 16 ≤ d.filesz ∧ word raw 24 8 = 0 := by
  rcases ok with main | data
  · obtain ⟨_,⟨_,_,_,_,_,_,file⟩,⟨_,_,_,_,sz,limit,fit⟩,off,mapped,ph,_,sep,
      zero,_,dyn,_,_,_,len,_⟩ := main
    change ro.va = 0 ∧ word raw 24 8 = 0 at zero
    exact ⟨zero.1,off,mapped,ph,file,by omega,sz,fit,limit,dyn,len,zero.2⟩
  · obtain ⟨_,⟨_,_,_,_,_,_,file⟩,⟨_,_,_,_,sz,limit,fit⟩,off,mapped,ph,_,hi,lo,
      _,va,entry,_,dyn,_,_,_,len,_⟩ := data
    exact ⟨va,off,mapped,ph,file,by omega,sz,fit,limit,dyn,len,entry⟩

private theorem span_iff (loads : select (headers raw) 1 = [ro,rw])
    (ok : Shape raw ro rw d) (n : Nat) : Span raw n ↔ n = rw.va+rw.memsz := by
  obtain ⟨_,_,_,_,_,before,_⟩ := facts ok
  constructor
  · rintro ⟨upper,s,mem,eq⟩
    have le := upper rw (by simp [loads])
    simp only [loads,List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl <;> omega
  · rintro rfl
    refine ⟨?_,rw,by simp [loads],rfl⟩
    intro s mem
    simp only [loads,List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl <;> omega

theorem decode_iff : decode raw = some l ↔ Geometry raw l := by
  constructor
  · intro hit
    unfold decode at hit
    split at hit
    · rename_i head
      simp only at hit
      split at hit
      · rename_i a b dyn loads seg none
        obtain ⟨ok,eq⟩ := Option.ite_none_right_eq_some.mp hit
        cases Option.some.inj eq
        exact ⟨head,none,⟨a,b,dyn,loads,seg,ok,rfl⟩,rfl,rfl,by simp [headers],
          (span_iff loads ok _).mpr rfl⟩
      · contradiction
    · contradiction
  · rintro ⟨head,noPH,⟨a,b,dyn,loads,seg,ok,va⟩,entry,ph,n,span⟩
    have size := (span_iff loads ok _).mp span
    simp only [headers,List.length_map,List.length_range] at n
    simp only [decode,if_pos head,loads,seg,noPH,if_pos ok,← size,← n,← ph,← entry,← va]

theorem Geometry.bounds (ok : Geometry raw l) :
    l.entry = 0 ∧ l.phdr = 64 ∧ 3 ≤ l.phnum ∧ l.phnum ≤ 64 ∧
    l.phdr+l.phnum*56 ≤ l.dynamic ∧ l.dynamic+16 ≤ l.size ∧ l.size ≤ 2^47 := by
  obtain ⟨head,_,⟨a,b,dyn,loads,_,sh,va⟩,entry,ph,n,span⟩ := ok
  obtain ⟨_,_,_,_,_,_,_,start,_,_,_,lo,hi,_⟩ := head
  obtain ⟨_,_,_,_,_,_,_,_,_,⟨_,_,_,_⟩,_,_⟩ := facts sh
  have size := (span_iff loads sh _).mp span
  simp only [headers,List.length_map,List.length_range] at n
  omega

/-- All three relocated pointers fit, together with the entire PHDR
table and at least one dynamic row. The entry is the base for these DSOs. -/
theorem Geometry.fits (ok : Geometry raw l) (small : bias < 2^63) :
    bias+l.entry = bias ∧ bias+l.phdr+l.phnum*56 ≤ bias+l.dynamic ∧
    bias+l.dynamic+16 ≤ bias+l.size ∧ bias+l.size < 2^64 := by
  obtain ⟨_,_,_,_,_,_,_⟩ := ok.bounds
  omega

theorem Geometry.segments (ok : Geometry raw l) :
    ∃ a b d, select (headers raw) 1 = [a,b] ∧ select (headers raw) 2 = [d] ∧
      Shape raw a b d ∧ l.size = b.va+b.memsz ∧ l.dynamic = d.va := by
  obtain ⟨_,_,⟨a,b,d,loads,dyn,sh,va⟩,_,_,_,span⟩ := ok
  exact ⟨a,b,d,loads,dyn,sh,(span_iff loads sh _).mp span,va⟩

theorem Geometry.loads (ok : Geometry raw l) :
    ∃ a b, select (headers raw) 1 = [a,b] ∧ l.size = b.va+b.memsz := by
  obtain ⟨a,b,_,loads,_,_,size,_⟩ := ok.segments
  exact ⟨a,b,loads,size⟩

def Profile (raw : Raw) (i : Image) :=
  GnuImage.Profile raw false i ∨ PageImage.Profile raw i

theorem total (profile : Profile raw i) (implicitTable : select (headers raw) 6 = []) :
    ∃ l, decode raw = some l := by
  have enough : Header raw false ∧ ∃ a b d, select (headers raw) 1 = [a,b] ∧
      select (headers raw) 2 = [d] ∧ Shape raw a b d := by
    rcases profile with ⟨head,a,b,d,loads,dyn,ok,_⟩ | ⟨head,a,b,d,loads,dyn,ok,_⟩
    · exact ⟨head,a,b,d,loads,dyn,.inl ok⟩
    · exact ⟨head,a,b,d,loads,dyn,.inr ok⟩
  obtain ⟨head,a,b,d,loads,dyn,ok⟩ := enough
  simp only [decode,if_pos head,loads,dyn,implicitTable,if_pos ok]
  exact ⟨_,rfl⟩

private theorem parsed (profile : Profile raw i) :
    i.raw = raw ∧ i.loads = select (headers raw) 1 ∧
      i.entry = word raw 24 8 ∧ DataImage.Ordered i := by
  rcases profile with main | data
  · have ord := DataImage.ordinary main
    obtain ⟨_,_,_,_,loads,_,_,src,layout,entry,_⟩ := main
    exact ⟨src,layout.trans loads.symm,entry,ord⟩
  · have ord := data.ordered
    obtain ⟨_,_,_,_,loads,_,sh,src,layout,entry,_⟩ := data
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,zero⟩ := facts (.inr sh)
    exact ⟨src,layout.trans loads.symm,entry.trans zero.symm,ord⟩

/-- The initialized memory range has exactly the corresponding file bytes. -/
def FileRange (i : Image) (raw : Raw) (p off n : Nat) :=
  read i p n = some (slice raw off n) ∧
    ∀ j < n, DataImage.byte i (p+j) = raw[off+j]?

private theorem mapped {seg : Segment} {p off n : Nat}
    (profile : Profile raw i) (mem : seg ∈ i.loads)
    (inside : Covers raw seg p n) (disp : offsetOf seg p = off) :
    FileRange i raw p off n := by
  obtain ⟨src,_,_,ord⟩ := parsed profile
  have fit : Covers i.raw seg p n := by rw [src]; exact inside
  refine ⟨?_,?_⟩
  · simp only [GnuImage.read,ord.locates mem fit,Option.map,src,disp]
  · intro j lt
    obtain ⟨lo,_,hi,endFile⟩ := inside
    have cov : Covers i.raw seg (p+j) 1 := by
      rw [src]
      exact ⟨by omega,by omega,by omega,endFile⟩
    have eq : offsetOf seg (p+j) = off+j := by unfold offsetOf at *; omega
    simp only [DataImage.byte,ord.locates mem cov,src,bind,Option.some_bind,eq]

theorem Geometry.bytes (ok : Geometry raw l) (profile : Profile raw i) :
    l.entry = i.entry ∧ FileRange i raw l.phdr 64 (l.phnum*56) ∧
      ∃ dyn, select (headers raw) 2 = [dyn] ∧
        FileRange i raw l.dynamic dyn.offset dyn.filesz := by
  obtain ⟨a,b,d,loads,dyn,sh,_,va⟩ := ok.segments
  obtain ⟨zero,off,_,table,endFile,_,_,last,_,⟨_,_,_,_⟩,len,_⟩ := facts sh
  obtain ⟨_,ph,lo,_,_,_,_⟩ := ok.bounds
  obtain ⟨_,_,_,entry,_,n,_⟩ := ok
  simp only [headers,List.length_map,List.length_range] at n
  obtain ⟨_,mem,addr,_⟩ := parsed profile
  rw [loads] at mem
  refine ⟨entry.trans addr.symm,mapped (seg := a) profile (by simp [mem]) ?_ ?_,
    d,dyn,mapped (seg := b) profile (by simp [mem]) ?_ ?_⟩
  · exact ⟨by omega,by omega,by omega,endFile⟩
  · simp [offsetOf,ph,zero,off]
  · exact ⟨by omega,by omega,by omega,last⟩
  · unfold offsetOf
    omega

/-- Once the first page and file length are fixed, editing a data
payload or the dynamic array cannot change link-map geometry. -/
theorem stable (head : Header raw false) (same : DataPrefix.Same raw other cut)
    (front : 4096 ≤ cut) : decode other = decode raw := by
  have fields := same.headers front head
  have layout (a b d : Segment) : Shape other a b d = Shape raw a b d := by
    simp (disch := omega) only [Shape,GnuImage.Layout,PageImage.Layout,DataImage.Layout,
      GnuImage.Load,fields,same.word,same.size]
    cases select (headers raw) 3 <;> rfl
  simp only [decode,if_pos (same.header front head),if_pos head,fields]
  split
  · rename_i a b d _ _ _
    rw [same.word (p := 24) (n := 8) (by omega),
      same.word (p := 32) (n := 8) (by omega),same.word (p := 56) (n := 2) (by omega)]
    simp only [layout]
  · rfl

end AbiLean.DiscoverMap
