/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverMap
import AbiLean.LiveMap

/-!
# Two successful file mappings of one shared object

The first mapping starts at an allocated base and covers the whole
span. A fixed writable mapping replaces every page after the first,
using offset zero of the same file. The projection below checks the
file offset and Linux protection bits for every PT_LOAD byte before
relocations and page sealing. Page padding outside those segments
need not agree with the segment model. Neither allocation success nor
the behavior of the kernel is inferred from the ELF file.
-/
namespace AbiLean.DiscoverOverlay
open GnuImage (Raw Image Segment Header Load headers select offsetOf)
open DataMemory (Memory)

def frontFlags (exec : Bool) : Nat := if exec then 5 else 4

abbrev Shape (raw : Raw) (exec : Bool) (size : Nat) (ro rw : Segment) : Prop :=
  Load raw ro (frontFlags exec) ∧ Load raw rw 6 ∧
  ro.va = 0 ∧ ro.offset = 0 ∧ ro.filesz = ro.memsz ∧ ro.memsz ≤ 4096 ∧
  64 + GnuImage.word raw 56 2 * 56 ≤ ro.filesz ∧ ro.filesz ≤ rw.offset ∧
  rw.offset < 4096 ∧ rw.va = rw.offset+4096 ∧ rw.filesz = rw.memsz ∧
  rw.va+rw.memsz = size ∧ size % 4096 = 0

def Profile (raw : Raw) (exec : Bool) (size : Nat) : Prop :=
  Header raw false ∧ ∃ ro rw, select (headers raw) 1 = [ro,rw] ∧ Shape raw exec size ro rw

def check (raw : Raw) (exec : Bool) (size : Nat) : Bool :=
  if Header raw false then
    match select (headers raw) 1 with
    | [ro,rw] => decide (Shape raw exec size ro rw)
    | _ => false
  else false

variable {raw other : Raw} {exec : Bool} {size bias addr cut : Nat}
  {i : Image} {p : Segment} {l : DiscoverMap.Layout}

theorem check_iff : check raw exec size = true ↔ Profile raw exec size := by
  constructor
  · unfold check
    split
    · rename_i head
      split
      · rename_i ro rw loads
        exact fun h => ⟨head,ro,rw,loads,of_decide_eq_true h⟩
      · simp
    · simp
  · rintro ⟨head,ro,rw,loads,shape⟩
    simp only [check,if_pos head,loads,decide_eq_true_eq]
    exact shape

theorem Profile.size_eq (ok : Profile raw exec size) (geo : DiscoverMap.Geometry raw l) :
    size = l.size := by
  obtain ⟨_,ro,rw,loads,_,_,_,_,_,_,_,_,_,_,_,endAt,_⟩ := ok
  obtain ⟨a,b,pair,span⟩ := geo.loads
  rw [loads] at pair
  cases pair
  exact endAt.symm.trans span.symm

theorem Profile.bounds (ok : Profile raw exec size) :
    4096 < size ∧ size % 4096 = 0 ∧ size ≤ 2^47 ∧ size - 4096 ≤ raw.size := by
  obtain ⟨_,_,_,_,_,⟨_,_,_,positive,_,upper,fit⟩,_,_,_,_,_,_,_,start,same,stop,align⟩ := ok
  omega

theorem Profile.retain (ok : Profile raw exec size) (same : DataPrefix.Same raw other cut)
    (front : 4096 ≤ cut) : Profile other exec size := by
  obtain ⟨head,ro,rw,loads,shape⟩ := ok
  refine ⟨same.header front head,ro,rw,by rw [same.headers front head,loads],?_⟩
  unfold Shape Load
  rw [same.word (by omega),same.size]
  exact shape

/-- Translation from ELF PF_R=4, PF_W=2, PF_X=1 to Linux PROT_READ=1,
PROT_WRITE=2, PROT_EXEC=4. -/
def prot (flags : Nat) := flags / 4 % 2 + 2 * (flags / 2 % 2) + 4 * (flags % 2)

structure Mapping where
  start : Nat
  length : Nat
  prot : Nat
  offset : Nat
  fixed : Bool
  deriving DecidableEq, Repr

structure Location where
  offset : Nat
  prot : Nat
  deriving DecidableEq, Repr

def reserve (exec : Bool) (size bias : Nat) : Mapping :=
  ⟨bias,size,if exec then 5 else 1,0,false⟩

def overlay (size bias : Nat) : Mapping :=
  ⟨bias+4096,size-4096,3,0,true⟩

/-- Install a successfully mapped half-open range at its returned
address. The fixed mapping has priority at every covered byte. -/
def Mapping.install (m : Mapping) (old : Nat → Option Location) (a : Nat) : Option Location :=
  if m.start ≤ a ∧ a < m.start + m.length then
    some ⟨m.offset + (a-m.start),m.prot⟩
  else old a

def resolve (exec : Bool) (size bias : Nat) :=
  (overlay size bias).install ((reserve exec size bias).install (fun _ => none))

def byte (raw : Raw) (exec : Bool) (size bias : Nat) : Memory := fun a => do
  let loc ← resolve exec size bias a
  raw[loc.offset]?

theorem outside (out : addr < bias ∨ bias+size ≤ addr) :
    resolve exec size bias addr = none := by
  simp only [resolve,Mapping.install,reserve,overlay]
  rw [if_neg (by omega),if_neg (by omega)]

theorem address (within : addr < size) :
    resolve exec size bias (bias+addr) =
      if addr < 4096 then some ⟨addr,if exec then 5 else 1⟩
      else some ⟨addr-4096,3⟩ := by
  simp only [resolve,Mapping.install,reserve,overlay,Nat.zero_add]
  by_cases short : addr < 4096
  · rw [if_neg (by omega),if_pos (by omega),if_pos short,Nat.add_sub_cancel_left]
  · rw [if_pos (by omega),if_neg short,Nat.add_sub_add_left]

/-- Page padding is mapped too. It is explicitly outside the PT_LOAD
equivalence claim, but every byte in the span has a file source. -/
theorem Profile.span (ok : Profile raw exec size) (bias addr : Nat) :
    byte raw exec size bias addr ≠ none ↔ bias ≤ addr ∧ addr < bias+size := by
  constructor
  · intro hit
    by_cases denied : bias ≤ addr ∧ addr < bias+size
    · exact denied
    have out : addr < bias ∨ bias+size ≤ addr := by omega
    simp [byte,outside out] at hit
  · rintro ⟨lo,hi⟩
    obtain ⟨large,aligned,_,fit⟩ := ok.bounds
    have eq : bias + (addr-bias) = addr := by omega
    have src := address (exec := exec) (bias := bias) (addr := addr-bias)
      (size := size) (by omega)
    rw [eq] at src
    rw [byte,src]
    split
    · have fit : addr-bias < raw.size := by omega
      simp [Array.getElem?_eq_getElem fit]
    · have fit : addr-bias-4096 < raw.size := by omega
      simp [Array.getElem?_eq_getElem fit]

theorem Profile.no_bss (ok : Profile raw exec size) (hit : p ∈ select (headers raw) 1) :
    p.filesz = p.memsz := by
  obtain ⟨_,ro,rw,loads,_,_,_,_,a,_,_,_,_,_,b,_⟩ := ok
  simp only [loads,List.mem_cons,List.not_mem_nil,or_false] at hit
  rcases hit with rfl | rfl <;> assumption

/-- Every PT_LOAD byte has the promised offset and permissions after
the two mappings. This includes all memory bytes, not just the header. -/
theorem Profile.projected (ok : Profile raw exec size) (hit : p ∈ select (headers raw) 1)
    (lo : p.va ≤ addr) (hi : addr < p.va+p.memsz) (bias : Nat) :
    resolve exec size bias (bias+addr) = some ⟨offsetOf p addr,prot p.flags⟩ ∧
    byte raw exec size bias (bias+addr) = raw[offsetOf p addr]? ∧
    offsetOf p addr < raw.size := by
  suffices aux : resolve exec size bias (bias+addr) = some ⟨offsetOf p addr,prot p.flags⟩ ∧
      offsetOf p addr < raw.size by
    refine ⟨aux.1,?_,aux.2⟩
    rw [byte,aux.1]
    rfl
  obtain ⟨_,ro,rw,loads,⟨flags,_,_,_,_,_,fit⟩,⟨flags',_,_,_,_,_,fit'⟩,roVA,roOff,
    roSame,roLimit,_,_,rwOff,rwVA,rwSame,endAt,_⟩ := ok
  simp only [loads,List.mem_cons,List.not_mem_nil,or_false] at hit
  rcases hit with h | h <;> subst p
  · rw [address (by omega),if_pos (by omega),flags,
      show offsetOf ro addr = addr by unfold offsetOf; omega]
    constructor
    · cases exec <;> rfl
    · omega
  · rw [address (by omega),if_neg (by omega),flags',
      show offsetOf rw addr = addr-4096 by unfold offsetOf; omega]
    exact ⟨rfl,by omega⟩

private theorem parts (pf : DiscoverMap.Profile raw i) :
    i.raw = raw ∧ i.loads = select (headers raw) 1 ∧ DataImage.Ordered i := by
  rcases pf with h | h
  · have ordered := DataImage.ordinary h
    obtain ⟨_,_,_,_,pair,_,_,eq,loads,_⟩ := h
    exact ⟨eq,loads.trans pair.symm,ordered⟩
  · have ordered := h.ordered
    obtain ⟨_,_,_,_,pair,_,_,eq,loads,_⟩ := h
    exact ⟨eq,loads.trans pair.symm,ordered⟩

theorem Profile.provider (ok : Profile raw exec size) (profile : PageImage.Profile raw i)
    (bias : Nat) (present : PageImage.byte i addr ≠ none) :
    byte raw exec size bias (bias+addr) = PageImage.byte i addr := by
  obtain ⟨v,old⟩ := Option.ne_none_iff_exists'.mp present
  obtain ⟨rawEq,loads,_⟩ := parts (.inr profile)
  obtain ⟨seg,mem,source⟩ := profile.byte_iff.mp old
  rw [loads] at mem
  have same := ok.no_bss mem
  rcases source with ⟨lo,hi,read⟩ | ⟨lo,hi,rfl⟩
  · rw [old,(ok.projected mem lo (by omega) bias).2.1, ← rawEq]
    exact read
  · omega

/-- The byte fetches for all successful ELF reads follow from the two
mappings, including for zero-length reads. -/
theorem Profile.maps (ok : Profile raw exec size) (profile : DiscoverMap.Profile raw i)
    (bias : Nat) : LiveMap.Maps (byte raw exec size bias) i bias := by
  obtain ⟨rawEq,loads,ordered⟩ := parts profile
  apply LiveMap.of_bytes ordered
  intro addr v ready
  obtain ⟨seg,selected,rawHit⟩ := Option.bind_eq_some.mp ready
  have mem := List.mem_of_find?_eq_some selected
  have good := List.find?_some selected
  have cov : GnuImage.Covers i.raw seg addr 1 := of_decide_eq_true good
  rw [loads] at mem
  have same := ok.no_bss mem
  obtain ⟨lo,hi,_⟩ := cov
  rw [(ok.projected mem lo (by omega) bias).2.1,← rawEq]
  exact rawHit

end AbiLean.DiscoverOverlay
