/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataAgreement
import AbiLean.DataPrefix
import AbiLean.DataSplice

/-!
# Varying all four data bytes without changing binding

The certificate checks actual file intervals, including the dynamic
records. For every successful candidate satisfying these extra bounds
we can construct a replacement with any first word. This theorem is
separate from the upper bound, which requires no editable range.
-/
namespace AbiLean.DataEdit
open DataFiles DataAgreement
open DataPrefix (Same)
open DataSplice (put)
open GnuImage (Image Raw locate offsetOf)
open GnuTables (tag)
open DataTables (Owner Provider)
open RelayFiles (File)

def early (i : Image) (cut p n : Nat) : Bool :=
  (locate i p n).any fun s => decide (offsetOf s p + n ≤ cut)

/-- Six reads cover STRTAB, SYMTAB, VERSYM, VERDEF, RELA and HASH.
Only the final operand starts at the edit point. -/
def Room (i : Image) (o : Owner) (cut : Nat) : Prop :=
  4096 ≤ cut ∧ cut+4 ≤ i.raw.size ∧
  (GnuImage.select (GnuImage.headers i.raw) 2).all
    (fun d => decide (d.offset + d.filesz ≤ cut)) = true ∧
  early i cut (tag i 5) (tag i 10) = true ∧ early i cut (tag i 6) 72 = true ∧
  early i cut (tag i 0x6ffffff0) 6 = true ∧ early i cut (tag i 0x6ffffffc) 56 = true ∧
  early i cut (tag i 7) 24 = true ∧ early i cut (tag i 4) 24 = true ∧
  (locate i o.addend 4).any (fun s => decide (offsetOf s o.addend = cut)) = true

instance (i o cut) : Decidable (Room i o cut) := by unfold Room; infer_instance

def editable (raw : Raw) (cut : Nat) : Bool :=
  (DataImage.parse raw).any fun i => (DataTables.ownerData i).any fun o => decide (Room i o cut)

variable {i : Image} {o : Owner} {cut p n v : Nat} {raw : Raw} {h : Host}
  {u : Base} {d : Data} {f : File} {x y : Nat}

private theorem before (same : Same i.raw raw cut) (ok : early i cut p n = true) :
    GnuImage.read {i with raw := raw} p n = GnuImage.read i p n := by
  rw [GnuImage.read,same.locate,GnuImage.read]
  cases hit : locate i p n with
  | none => rfl
  | some s =>
    have lt : offsetOf s p + n ≤ cut := by simpa [early,hit] using ok
    exact congrArg some (same.bytes _ _ lt)

private theorem unchanged (same : Same i.raw raw cut) (room : Room i o cut)
    (file : Provider i o) : Provider {i with raw := raw} o := by
  obtain ⟨_,_,_,a,b,c,d,e,g,_⟩ := room
  obtain ⟨t,rel,⟨s,y,z,v⟩,read,checks,eq⟩ := file
  refine ⟨t,rel,⟨(before same a).trans s,(before same b).trans y,(before same c).trans z,
    (before same d).trans v⟩,(before same e).trans read,?_,eq⟩
  obtain ⟨tags,common,count,deps,hash,symbols,slot,kind,positive,
    size,lo,hi,align,wr,start,stop,four,wr',apart⟩ := checks
  refine ⟨tags,common,count,deps,(before same g).trans hash,symbols,slot,kind,positive,
    size,lo,hi,align,?_,start,stop,four,?_,apart⟩
  · rw [GnuImage.writable,same.locate]
    exact wr
  · rw [GnuImage.writable,same.locate]
    exact wr'

def edit (f : File) (cut v : Nat) : File := (f.1,put f.2 cut v)

/-- A replacement retains its SONAME, symbol, version, relocation and
mapping. The changed image itself supplies the prescribed operand. -/
theorem replace (file : Supplied u f d) (ok : editable f.2 cut = true)
    (bound : v < 2^32) :
    ∃ t, Supplied u (edit f cut v) t ∧ t.info = d.info ∧ Left t v ∧
      (∀ p, p < cut ∨ cut+4 ≤ p → t.img.raw[p]? = d.img.raw[p]?) := by
  obtain ⟨profile,provider,syms,ident⟩ := file
  have room : Room d.img d.info cut := by
    simpa [editable,(DataImage.parse_iff _ _).mpr profile,
      (DataTables.owner_iff _ _).mpr provider] using ok
  have eq : d.img.raw = f.2 := by
    obtain ⟨_,_,_,_,_,_,_,hit,_⟩ := profile
    exact hit
  let raw := put d.img.raw cut v
  have fit := room.2.1
  have same : Same d.img.raw raw cut :=
    ⟨DataSplice.size fit,fun _ _ early => DataSplice.before fit early⟩
  have dyn := List.all_eq_true.mp room.2.2.1
  have image : DataImage.Profile raw {d.img with raw := raw} :=
    DataPrefix.profile (i := d.img) (eq.symm ▸ profile) same room.1
      (fun seg mem => of_decide_eq_true (dyn seg mem))
  have target : GnuImage.read {d.img with raw := raw} d.info.addend 4 =
      some (DataMemory.encode v 4) := by
    obtain ⟨_,_,_,_,_,_,_,_,_,cell⟩ := room
    rw [GnuImage.read,same.locate]
    cases hit : locate d.img d.info.addend 4 with
    | none => simp [hit] at cell
    | some seg =>
      have start : offsetOf seg d.info.addend = cut := by simpa [hit] using cell
      change some (GnuImage.slice raw (offsetOf seg d.info.addend) 4) = _
      rw [start,DataSplice.at_cut fit]
  have newImage : DataImage.Profile (edit f cut v).2 {d.img with raw := raw} := by
    change DataImage.Profile (put f.2 cut v) _
    rw [← eq]
    exact image
  exact ⟨⟨{d.img with raw := raw},d.info,d.slot⟩,
    ⟨newImage,unchanged same room provider,syms,ident⟩,rfl,
    DataSplice.word _ target bound,fun _ far => DataSplice.outside fit far⟩

private theorem same_binding {t : Data} (ready : Bound u d) (eq : t.info = d.info) : Bound u t := by
  cases d
  cases t
  cases eq
  exact ready

theorem every_word (old : Seen h (some f) (.returned x y))
    (ok : editable f.2 cut = true) (bound : v < 2^32) :
    Seen h (some (edit f cut v)) (.returned v y) := by
  cases old with
  | returned base file ready _ second =>
    obtain ⟨t,new,eq,first,_⟩ := replace file ok bound
    exact .returned base new (same_binding ready eq) first second

end AbiLean.DataEdit
