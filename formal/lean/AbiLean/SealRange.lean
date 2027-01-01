/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataPrefix

/-!
# The page range of a GNU_RELRO request

The ELF64 header and the actual program header array supply the range,
independently of the cached loads and tags. This profile requires one
file-backed R GNU_RELRO record embedded in the second, RW load. The
surrounding ELF decoder remains responsible for dynamic table contents.
-/
namespace AbiLean.SealRange
open GnuImage (Raw Image Segment Header Load Embedded select headers word)

def kind : Nat := 0x6474e552

abbrev Shape (f : Raw) (ro rw r : Segment) :=
  (ro.flags = 4 ∨ ro.flags = 5) ∧ Load f ro ro.flags ∧ Load f rw 6 ∧
  ro.offset = 0 ∧ ro.filesz = ro.memsz ∧ 64 + word f 56 2 * 56 ≤ ro.filesz ∧
  ro.filesz ≤ rw.offset ∧ ro.va + ro.memsz ≤ rw.va - rw.va % 4096 ∧
  Embedded rw r ∧ r.flags = 4 ∧ r.align = 1 ∧ 0 < r.memsz

def Present (f : Raw) (r : Segment) :=
  (Header f true ∨ Header f false) ∧ select (headers f) kind = [r] ∧
    ∃ ro rw, select (headers f) 1 = [ro,rw] ∧ Shape f ro rw r

def extract (f : Raw) : Option Segment :=
  if Header f true ∨ Header f false then
    match select (headers f) 1, select (headers f) kind with
    | [ro,rw],[r] => if Shape f ro rw r then some r else none
    | _,_ => none
  else none

variable {f raw : Raw} {i : Image} {r ro rw : Segment} {bias start count p cut : Nat}

theorem extract_iff : extract f = some r ↔ Present f r := by
  constructor
  · intro ok
    unfold extract at ok
    split at ok
    · rename_i head
      split at ok
      · rename_i a b t loads rel
        obtain ⟨sh,eq⟩ := Option.ite_none_right_eq_some.mp ok
        cases Option.some.inj eq
        exact ⟨head,rel,a,b,loads,sh⟩
      · contradiction
    · contradiction
  · rintro ⟨head,rel,a,b,loads,sh⟩
    simp only [extract,if_pos head,loads,rel,if_pos sh]

theorem Present.header (h : Present f r) :
    ∃ j < word f 56 2, GnuImage.segmentAt f j = r ∧ r.kind = kind := by
  have mem : r ∈ select (headers f) kind := by rw [h.2.1]; simp
  obtain ⟨mem,eq⟩ := List.mem_filter.mp mem
  obtain ⟨j,hit,raw⟩ := List.mem_map.mp mem
  exact ⟨j,List.mem_range.mp hit,raw,by simpa using eq⟩

theorem Present.inside (h : Present f r) (loads : select (headers f) 1 = [ro,rw]) :
    rw.flags = 6 ∧ rw.va ≤ r.va ∧ r.va + r.memsz ≤ rw.va + rw.filesz ∧
      r.va + r.memsz ≤ rw.va + rw.memsz ∧ rw.va + rw.memsz ≤ 2^47 ∧
      ro.va + ro.memsz ≤ rw.va - rw.va % 4096 := by
  obtain ⟨_,_,a,b,eq,sh⟩ := h
  simp only [loads,List.cons.injEq,and_true] at eq
  obtain ⟨rfl,rfl⟩ := eq
  obtain ⟨_,_,⟨flag,_,_,_,le,fit,_⟩,_,_,_,_,sep,⟨_,_,_,_⟩,_⟩ := sh
  exact ⟨flag,by omega,by omega,by omega,fit,sep⟩

theorem Present.limit (h : Present f r) : r.va + r.memsz ≤ 2^47 := by
  obtain ⟨_,_,loads,_⟩ := h.2.2
  obtain ⟨_,_,_,le,hi,_⟩ := h.inside loads
  exact Nat.le_trans le hi

/-- The glibc-style range rounds both relocated endpoints down. -/
def down (a : Nat) := a / 4096 * 4096

def inspect (i : Image) (bias : Nat) : Option (Nat × Nat) := do
  let r ← extract i.raw
  let lo := down (bias+r.va)
  let hi := down (bias+r.va+r.memsz)
  if bias % 4096 = 0 ∧ bias+r.va+r.memsz < 2^64 ∧ lo < hi then
    some (lo,hi-lo)
  else none

/-- A boundary is the unique aligned address whose page contains p.
The exclusive end obeys exactly the same condition as the start. -/
def Boundary (a p : Nat) := a % 4096 = 0 ∧ a ≤ p ∧ p < a+4096

def Layout (i : Image) (bias start count : Nat) :=
  ∃ r, Present i.raw r ∧ bias % 4096 = 0 ∧ bias+r.va+r.memsz < 2^64 ∧
    0 < count ∧ Boundary start (bias+r.va) ∧ Boundary (start+count) (bias+r.va+r.memsz)

theorem boundary_iff : Boundary start p ↔ start = down p := by
  unfold Boundary down
  omega

theorem inspect_iff : inspect i bias = some (start,count) ↔ Layout i bias start count := by
  constructor
  · intro h
    obtain ⟨r,raw,hit⟩ := Option.bind_eq_some.mp h
    obtain ⟨⟨align,fit,nonempty⟩,eq⟩ := Option.ite_none_right_eq_some.mp hit
    obtain ⟨a,b⟩ := Prod.mk.inj (Option.some.inj eq)
    subst start count
    refine ⟨r,extract_iff.mp raw,align,fit,by omega,boundary_iff.mpr rfl,
      boundary_iff.mpr ?_⟩
    omega
  · rintro ⟨r,raw,align,fit,positive,lo,hi⟩
    have a := boundary_iff.mp lo
    have b := boundary_iff.mp hi
    simp only [inspect,extract_iff.mpr raw,bind,Option.bind,← a,← b]
    rw [if_pos ⟨align,fit,by omega⟩,Nat.add_sub_cancel_left]

theorem Layout.bounds (h : Layout i bias start count) :
    start % 4096 = 0 ∧ count % 4096 = 0 ∧ 0 < count ∧ start+count < 2^64 := by
  obtain ⟨_,_,_,fit,positive,⟨a,_,_⟩,⟨b,_,_⟩⟩ := h
  exact ⟨a,by omega,positive,by omega⟩

theorem Layout.address (h : Layout i bias start count) :
    bias % 4096 = 0 ∧ bias ≤ start ∧ bias < 2^64 := by
  obtain ⟨_,_,align,fit,_,⟨_,_,_⟩,_⟩ := h
  exact ⟨align,by omega,by omega⟩

theorem shift (ok : inspect i 0 = some (start,count)) (align : bias % 4096 = 0)
    (small : bias < 2^63) : inspect i bias = some (bias+start,count) := by
  obtain ⟨r,raw,_,_,pos,⟨_,_,_⟩,⟨_,_,_⟩⟩ := inspect_iff.mp ok
  have := raw.limit
  exact inspect_iff.mpr ⟨r,raw,align,by omega,pos,by unfold Boundary; omega,
    by unfold Boundary; omega⟩

theorem Layout.boundaries (h : Layout i bias start count) (raw : Present i.raw r) :
    Boundary start (bias+r.va) ∧ Boundary (start+count) (bias+r.va+r.memsz) := by
  obtain ⟨s,hs,_,_,_,a,b⟩ := h
  cases Option.some.inj ((extract_iff.mpr hs).symm.trans (extract_iff.mpr raw))
  exact ⟨a,b⟩

/-- A page is included iff its end passes the raw start but does not
exceed the raw end. A leading fragment of a page can thus be protected
even when it lies before the first writable load byte. -/
theorem Layout.byte_iff (h : Layout i bias start count) (raw : Present i.raw r) (p : Nat) :
    (start ≤ p ∧ p < start+count) ↔
      bias+r.va < down p + 4096 ∧ down p + 4096 ≤ bias+r.va+r.memsz := by
  obtain ⟨⟨_,_,_⟩,⟨_,_,_⟩⟩ := h.boundaries raw
  unfold down
  omega

theorem Layout.leading (h : Layout i bias start count) (raw : Present i.raw r)
    (lo : down (bias+r.va) ≤ p) (before : p < bias+r.va) : start ≤ p ∧ p < start+count := by
  obtain ⟨a,⟨_,_,_⟩⟩ := h.boundaries raw
  have eq := boundary_iff.mp a
  obtain ⟨_,_,_⟩ := a
  have := h.bounds.2.2.1
  omega

/-- Even bytes requested by RELRO remain outside this protection if
the final page is only partly covered. No other permissions are inferred. -/
theorem Layout.trailing (h : Layout i bias start count) (raw : Present i.raw r)
    (last : down (bias+r.va+r.memsz) ≤ p) (inside : p < bias+r.va+r.memsz) :
    start+count ≤ p ∧ (bias+r.va+r.memsz) % 4096 ≠ 0 := by
  have eq := boundary_iff.mp (h.boundaries raw).2
  unfold down at last eq
  omega

/-- The protection stays in pages mapped for the RW segment. It
cannot cover a byte belonging to the earlier R or RX segment. -/
theorem Layout.mapping (h : Layout i bias start count)
    (loads : select (headers i.raw) 1 = [ro,rw]) :
    bias+ro.va+ro.memsz ≤ bias+down rw.va ∧ bias+down rw.va ≤ start ∧
      start+count ≤ bias+rw.va+rw.filesz ∧ start+count ≤ bias+rw.va+rw.memsz := by
  obtain ⟨_,raw,align,_,_,⟨_,_,_⟩,⟨_,_,_⟩⟩ := h
  obtain ⟨_,_,_,_,_,_⟩ := raw.inside loads
  unfold down
  omega

/-- Rejection for a present record includes the case where both
endpoints fall on the same page. The profile requires a real seal. -/
theorem rejected (raw : Present i.raw r) :
    inspect i bias = none ↔ bias % 4096 ≠ 0 ∨ 2^64 ≤ bias+r.va+r.memsz ∨
      down (bias+r.va) = down (bias+r.va+r.memsz) := by
  simp only [inspect,extract_iff.mpr raw,bind,Option.bind]
  split
  · constructor
    · intro h; contradiction
    · intro h
      unfold down at *
      exfalso
      omega
  · constructor
    · intro _
      unfold down at *
      omega
    · exact fun _ => rfl

/-- Replacing payload bytes past the first page preserves the request.
Both data files have the same size and the old one has a DSO header. -/
theorem stable (header : Header i.raw false) (same : DataPrefix.Same i.raw raw cut)
    (front : 4096 ≤ cut) : inspect {i with raw} bias = inspect i bias := by
  have keep : extract raw = extract i.raw := by
    simp (disch := omega) only [extract,Header,Shape,Load,same.headers front header,
      same.word,same.bytes,same.size]
  simp only [inspect,keep]

end AbiLean.SealRange
