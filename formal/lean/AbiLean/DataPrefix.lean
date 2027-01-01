/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataImage

/-!
# File changes beyond the loading metadata

Only the ELF header, the complete program header table and the dynamic
array are needed to preserve this mapping profile. The contents of other
tables and data operands are separate obligations for their consumers.
-/
namespace AbiLean.DataPrefix
open GnuImage (Raw Image Segment Header select)

structure Same (x y : Raw) (cut : Nat) : Prop where
  size : y.size = x.size
  bytes : ∀ p n, p + n ≤ cut → GnuImage.slice y p n = GnuImage.slice x p n

variable {x y : Raw} {i : Image} {cut : Nat} {ro rw d : Segment}

theorem Same.word (same : Same x y cut) {p n : Nat} (inRange : p + n ≤ cut) :
    GnuImage.word y p n = GnuImage.word x p n :=
  congrArg DsoLoad.littleEndian (same.bytes p n inRange)

theorem Same.header (same : Same x y cut) (front : 4096 ≤ cut) (ok : Header x false) :
    Header y false := by
  unfold GnuImage.Header
  simp (disch := omega) only [same.size,same.bytes,same.word]
  exact ok

/-- The maximum accepted program header count is 64. Even with that
many entries the entire table fits into the first 4096 bytes. -/
theorem Same.headers (same : Same x y cut) (front : 4096 ≤ cut) (ok : Header x false) :
    GnuImage.headers y = GnuImage.headers x := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,bound,_⟩ := ok
  unfold GnuImage.headers
  rw [same.word (by omega)]
  apply List.map_inj_left.mpr
  intro j mem
  have lt := List.mem_range.mp mem
  simp (disch := omega) only [GnuImage.segmentAt,same.word]

theorem Same.layout (same : Same x y cut) (front : 4096 ≤ cut) (head : Header x false)
    (ok : DataImage.Layout x ro rw d) : DataImage.Layout y ro rw d := by
  unfold DataImage.Layout GnuImage.Load
  simp (disch := omega) only [same.headers front head,same.size,same.word]
  exact ok

theorem Same.rows (same : Same x y cut) (within : d.offset + d.filesz ≤ cut) :
    GnuImage.rows y d = GnuImage.rows x d := by
  apply List.map_inj_left.mpr
  intro j mem
  have lt := List.mem_range.mp mem
  simp (disch := omega) only [GnuImage.tagAt,same.word]

theorem profile (ok : DataImage.Profile x i) (same : Same x y cut) (front : 4096 ≤ cut)
    (dyn : ∀ d ∈ select (GnuImage.headers x) 2, d.offset + d.filesz ≤ cut) :
    DataImage.Profile y {i with raw := y} := by
  obtain ⟨head,ro,rw,d,loads,sel,layout,_,sections,entry,tags⟩ := ok
  have headers := same.headers front head
  refine ⟨same.header front head,ro,rw,d,by rw [headers,loads],by rw [headers,sel],
    same.layout front head layout,rfl,sections,entry,?_⟩
  rw [same.rows (dyn d (by simp [sel]))]
  exact tags

theorem Same.locate (same : Same i.raw y cut) (addr n : Nat) :
    GnuImage.locate {i with raw := y} addr n = GnuImage.locate i addr n := by
  simp only [GnuImage.locate,GnuImage.Covers,same.size]

theorem Same.read (same : Same i.raw y cut) {addr n : Nat} {s : Segment}
    (loc : GnuImage.locate i addr n = some s)
    (within : GnuImage.offsetOf s addr + n ≤ cut) :
    GnuImage.read {i with raw := y} addr n = GnuImage.read i addr n := by
  simp only [GnuImage.read,same.locate,loc,Option.map_some]
  exact congrArg some (same.bytes _ _ within)

end AbiLean.DataPrefix
