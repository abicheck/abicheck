/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasFiles
import AbiLean.AliasBytes
import AbiLean.DataPrefix

/-!
# Realizing compatible overlapping operands in an ELF file

A certificate locates both windows in one file-backed PT_LOAD, beyond
all the metadata consumed by the parser. The two file offsets then have
exactly the same byte coincidences as the virtual addresses. An edit of
their union realizes any compatible pair, keeping the symbol definitions,
relocation records, and the rest of the file fixed.
-/
namespace AbiLean.AliasEdit
open AliasFiles (Base Data Supplied)
open AliasBytes (Joint place)
open DataMemory (Memory load)
open DataPrefix (Same)
open GnuImage (Image Raw Segment Covers offsetOf locate read slice slice_eq)
open GnuTables (tag)
open RelayFiles (File)

def early (i : Image) (cut p n : Nat) : Bool :=
  (locate i p n).any fun s => decide (offsetOf s p + n ≤ cut)

/-- Only live tables are checked. Section headers do not enter this profile.
Zero-filled windows remain valid for reads but lack a raw-byte edit here. -/
def Room (d : Data) (cut : Nat) : Prop :=
  let i := d.img
  4096 ≤ cut ∧
  (GnuImage.select (GnuImage.headers i.raw) 2).all
    (fun s => decide (s.offset + s.filesz ≤ cut)) = true ∧
  early i cut (tag i 5) (tag i 10) = true ∧ early i cut (tag i 6) 96 = true ∧
  early i cut (tag i 0x6ffffff0) 8 = true ∧ early i cut (tag i 0x6ffffffc) 56 = true ∧
  early i cut (tag i 7) 48 = true ∧ early i cut (tag i 4) 36 = true ∧
  ∃ s ∈ i.loads, s.flags = 6 ∧ Covers i.raw s d.p 4 ∧ Covers i.raw s d.q 4 ∧
    cut ≤ offsetOf s d.p ∧ cut ≤ offsetOf s d.q

instance (d cut) : Decidable (Room d cut) := by unfold Room; infer_instance

def editable (raw : Raw) (cut : Nat) : Bool :=
  (PageImage.parse raw).any fun i => (AliasTables.ownerData i).any fun d => decide (Room d cut)

variable {i : Image} {s : Segment} {d : Data} {u : Base} {f : File}
  {raw src : Raw} {cut p q n k x y v : Nat}

theorem profile (ok : PageImage.Profile src i) (same : Same src raw cut) (front : 4096 ≤ cut)
    (dyn : ∀ d ∈ GnuImage.select (GnuImage.headers src) 2, d.offset + d.filesz ≤ cut) :
    PageImage.Profile raw {i with raw := raw} := by
  obtain ⟨head,ro,rw,d,loads,sel,layout,_,sections,entry,tags⟩ := ok
  have headers := same.headers front head
  refine ⟨same.header front head,ro,rw,d,by rw [headers,loads],by rw [headers,sel],
    ?_,rfl,sections,entry,?_⟩
  · unfold DataImage.Layout GnuImage.Load
    simp (disch := omega) only [headers,same.size,same.word]
    exact layout
  · rw [same.rows (dyn d (by simp [sel]))]
    exact tags

private theorem before (same : Same i.raw raw cut) (ok : early i cut p n = true) :
    read {i with raw := raw} p n = read i p n := by
  cases loc : locate i p n with
  | none => simp [early,loc] at ok
  | some s => exact same.read loc (by simpa [early,loc] using ok)

theorem metadata (ok : AliasTables.Provider d) (room : Room d cut)
    (same : Same d.img.raw raw cut) :
    AliasTables.Provider {d with img := {d.img with raw := raw}} := by
  obtain ⟨_,_,a,b,c,e,g,h,_⟩ := room
  obtain ⟨r,⟨str,syms,indices,vers,rel,hash⟩,rules,eq⟩ := ok
  refine ⟨r,⟨(before same a).trans str,(before same b).trans syms,
    (before same c).trans indices,(before same e).trans vers,(before same g).trans rel,
    (before same h).trans hash⟩,?_,?_⟩
  · obtain ⟨tags,deps,paths,versions,left,right,rest⟩ := rules
    obtain ⟨la,lb,lc,ld,le,lf,lg,lh,wa⟩ := left
    obtain ⟨ra,rb,rc,rd,re,rf,rg,rh,wb⟩ := right
    refine ⟨tags,deps,paths,versions,⟨la,lb,lc,ld,le,lf,lg,lh,?_⟩,
      ⟨ra,rb,rc,rd,re,rf,rg,rh,?_⟩,rest⟩
    · rw [GnuImage.writable,same.locate]
      exact wa
    · rw [GnuImage.writable,same.locate]
      exact wb
  · exact congrArg (fun t => {t with img := {t.img with raw := raw}}) eq

def put (src : Raw) (p q x y : Nat) : Raw :=
  Array.ofFn fun i : Fin src.size =>
    (place (fun k => src[k]?) p 4 q 4 x y i.val).getD src[i.val]

theorem size (src : Raw) (p q x y : Nat) : (put src p q x y).size = src.size :=
  Array.size_ofFn _

private theorem written (bound : k < src.size) :
    (put src p q x y)[k]? =
      some ((place (fun j => src[j]?) p 4 q 4 x y k).getD src[k]) := by
  simp [put,Array.getElem?_eq_getElem,Array.getElem_ofFn,bound]

theorem outside (bound : k < src.size) (left : k < p ∨ p+4 ≤ k)
    (right : k < q ∨ q+4 ≤ k) : (put src p q x y)[k]? = src[k]? := by
  rw [written bound,AliasBytes.place_outside _ _ _ left right,Array.getElem?_eq_getElem bound]
  rfl

private theorem same (bound : cut ≤ src.size) (left : cut ≤ p) (right : cut ≤ q) :
    Same src (put src p q x y) cut := by
  refine ⟨size _ _ _ _ _,?_⟩
  intro off len early
  apply List.ext_getElem?
  intro j
  rw [slice_eq,slice_eq,List.getElem?_take,List.getElem?_take,List.getElem?_drop,List.getElem?_drop]
  split
  · change (put src p q x y)[off+j]? = src[off+j]?
    exact outside (by omega) (by omega) (by omega)
  · rfl

private theorem installed {a : Nat} (bound : a+4 ≤ src.size)
    (ok : load (place (fun j => src[j]?) p 4 q 4 x y) a 4 = some v) :
    load (fun j => (put src p q x y)[j]?) a 4 = some v := by
  refine Eq.trans (DataMemory.load_same ?_) ok
  intro j lt
  have fit : a+j < src.size := by omega
  obtain ⟨b,hb⟩ := Option.ne_none_iff_exists'.mp (AliasBytes.present ok lt)
  rw [written fit,hb]
  rfl

private theorem inside (cov : Covers src s p 4) : offsetOf s p + 4 ≤ src.size := by
  obtain ⟨_,_,_,_⟩ := cov
  unfold offsetOf
  omega

theorem from_raw (ok : PageImage.Profile raw i) (mem : s ∈ i.loads)
    (cov : Covers i.raw s p 4)
    (hit : load (fun j => i.raw[j]?) (offsetOf s p) 4 = some v) :
    load (PageImage.byte i) p 4 = some v := by
  apply AliasBytes.from_bytes (AliasBytes.fits hit)
  intro j lt
  rw [← AliasBytes.byte_at hit lt]
  obtain ⟨b,hb⟩ := Option.ne_none_iff_exists'.mp (AliasBytes.present hit lt)
  rw [hb]
  apply ok.byte_iff.mpr
  obtain ⟨lo,_,endPos,_⟩ := cov
  have shift : offsetOf s (p+j) = offsetOf s p+j := by unfold offsetOf; omega
  exact ⟨s,mem,.inl ⟨by omega,by omega,by rw [shift]; exact hb⟩⟩

theorem certified (file : Supplied u f d) :
    editable f.2 cut = true ↔ Room d cut := by
  have provider := (AliasTables.owner_iff d.img d).mpr ⟨rfl,file.2.1⟩
  simp [editable,(PageImage.parse_iff _ _).mpr file.1,provider]

theorem replace (file : Supplied u f d) (ok : editable f.2 cut = true)
    (joint : Joint d.p 4 d.q 4 x y) :
    ∃ g t, Supplied u g t ∧ t.lib = d.lib ∧ t.slot = d.slot ∧ t.peer = d.peer ∧
      t.p = d.p ∧ t.q = d.q ∧
      load (PageImage.byte t.img) t.p 4 = some x ∧ load (PageImage.byte t.img) t.q 4 = some y := by
  have room := (certified file).mp ok
  obtain ⟨front,dyn,_,_,_,_,_,_,s,mem,_,left,right,lo,hi⟩ := room
  have toFile : Joint (offsetOf s d.p) 4 (offsetOf s d.q) 4 x y := by
    apply (AliasBytes.relocate _).mp joint
    intro a _ b _
    have start := left.1
    have other := right.1
    unfold offsetOf
    omega
  obtain ⟨fx,fy,agree⟩ := AliasBytes.joint_iff.mp toFile
  let raw := put d.img.raw (offsetOf s d.p) (offsetOf s d.q) x y
  let t : Data := {d with img := {d.img with raw := raw}}
  have stable : Same d.img.raw raw cut :=
    same (Nat.le_trans lo (Nat.le_trans (Nat.le_add_right _ _) (inside left))) lo hi
  have old : PageImage.Profile d.img.raw d.img := by
    have eq : d.img.raw = f.2 := by
      obtain ⟨_,_,_,_,_,_,_,rawEq,_⟩ := file.1
      exact rawEq
    exact eq.symm ▸ file.1
  have new : PageImage.Profile raw t.img :=
    profile old stable front (fun a h => of_decide_eq_true (List.all_eq_true.mp dyn a h))
  have valid : Supplied u (f.1,raw) t := ⟨new,metadata file.2.1 ((certified file).mp ok) stable,file.2.2⟩
  have l : Covers raw s d.p 4 := by unfold Covers; rw [stable.size]; exact left
  have r : Covers raw s d.q 4 := by unfold Covers; rw [stable.size]; exact right
  refine ⟨_,_,valid,rfl,rfl,rfl,rfl,rfl,?_,?_⟩
  · exact from_raw new mem l (installed (inside left)
      (AliasBytes.place_left _ fx (offsetOf s d.q) 4 y))
  · exact from_raw new mem r (installed (inside right) (AliasBytes.place_right _ fy agree))

end AbiLean.AliasEdit
