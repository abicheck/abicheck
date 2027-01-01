/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerModel
import AbiLean.AliasPlacement
import AbiLean.AliasModes

/-! Recover the data needed for arbitration from the actual mapped bytes.
Each leaf is a complete ELF image. Its dependency role is checked only
after decoding. An unsupported file is distinct from a missing file. -/
namespace AbiLean.OwnerFiles
open AliasFiles (Base Host Data Primary Supplied)
open OwnerModel
open RelayFiles (File)
open DataMemory (load)
open PageImage (byte)

def Leaf (f : File) (d : Data) := PageImage.Profile f.2 d.img ∧ AliasTables.Provider d

def Preload (u : Base) (g : File) (t : Data) :=
  Leaf g t ∧ Earlier (requireOf u) (facts g t 0 0)

def Words (d : Data) (x y : Nat) :=
  load (byte d.img) d.p 4 = some x ∧ load (byte d.img) d.q 4 = some y

def Domain (h : Host) (c pre : Option File) :=
  ∃ u, Primary h u ∧ (∀ f, c = some f → ∃ d, Supplied u f d) ∧
    (∀ g, pre = some g → ∃ t, Preload u g t)

variable {h : Host} {f g : File} {u : Base} {d t : Data} {x y : Nat}
  {v : Offer} {r : Demand} {c pre : Option File}

theorem demand_iff : demand h = some r ↔ ∃ u, Primary h u ∧ requireOf u = r := by
  simp [demand,Option.map_eq_some,AliasFiles.parseBase_iff]

theorem leaf (file : Supplied u f d) : Leaf f d := ⟨file.1,file.2.1⟩

theorem Leaf.left (file : Leaf f d) :
    ∀ i < 4, byte d.img (d.p+i) ≠ none :=
  file.1.mapped file.2.cells.1.2.2

theorem Leaf.right (file : Leaf f d) :
    ∀ i < 4, byte d.img (d.q+i) ≠ none :=
  file.1.mapped file.2.cells.2.2.2

theorem Leaf.total (file : Leaf f d) : ∃ x y, Words d x y := by
  obtain ⟨_,a⟩ := PageRead.load_exists file.left
  obtain ⟨_,b⟩ := PageRead.load_exists file.right
  exact ⟨_,_,a,b⟩

theorem Leaf.bounds (file : Leaf f d) :
    8208 ≤ d.p ∧ d.p+4 ≤ 16384 ∧ 8208 ≤ d.q ∧ d.q+4 ≤ 16384 := by
  obtain ⟨⟨a,b,_⟩,c,e,_⟩ := file.2.cells
  exact ⟨a,b,c,e⟩

theorem Leaf.valid (file : Leaf g t) (base : Primary h u) (needed : Supplied u f d) :
    AliasPlacement.Valid u t := by
  obtain ⟨a,b,c,e,g',i,j,k,l,m,n,o,p,q,r,_⟩ := AliasPlacement.valid base needed
  exact ⟨a,b,c,e,g',i,j,k,l,m,n,o,p,q,r,file.bounds⟩

theorem offer_iff : offer f = some v ↔
    ∃ d x y, Leaf f d ∧ Words d x y ∧ facts f d x y = v := by
  constructor
  · intro ok
    obtain ⟨i,img,h⟩ := Option.bind_eq_some.mp ok
    obtain ⟨j,obj,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨rfl,pr⟩ := (AliasTables.owner_iff i j).mp obj
    obtain ⟨_,a,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨_,b,h⟩ := Option.bind_eq_some.mp h
    exact ⟨_,_,_,⟨(PageImage.parse_iff _ _).mp img,pr⟩,⟨a,b⟩,Option.some.inj h⟩
  · rintro ⟨d,x,y,⟨img,pr⟩,⟨a,b⟩,rfl⟩
    simp [offer,bind,(PageImage.parse_iff _ _).mpr img,
      (AliasTables.owner_iff _ d).mpr ⟨rfl,pr⟩,a,b]

theorem projected (file : Leaf f d) (w : Words d x y) :
    offer f = some (facts f d x y) := offer_iff.mpr ⟨_,_,_,file,w,rfl⟩

theorem required (file : Supplied u f d) :
    Required (requireOf u) (facts f d x y) := file.2.2

theorem earlier (p : Preload u g t) :
    Earlier (requireOf u) (facts g t x y) := p.2

theorem domain_iff {m : PageModel.Mode} :
    Domain h c pre ↔ ∃ r, inspect h c pre m = some r := by
  constructor
  · rintro ⟨u,base,needed,other⟩
    have req := demand_iff.mpr ⟨_,base,rfl⟩
    cases c with
    | none =>
      cases pre with
      | none => simp [inspect,bind,req,offerOpt,evaluate]
      | some g =>
        obtain ⟨t,p⟩ := other _ rfl
        obtain ⟨x,y,w⟩ := p.1.total
        simp [inspect,bind,req,offerOpt,projected p.1 w,evaluate,if_pos (earlier p)]
    | some f =>
      obtain ⟨d,file⟩ := needed _ rfl
      obtain ⟨x,y,w⟩ := (leaf file).total
      cases pre with
      | none =>
        simp [inspect,bind,req,offerOpt,projected (leaf file) w,evaluate,
          if_pos (required file)]
      | some g =>
        obtain ⟨t,p⟩ := other _ rfl
        obtain ⟨v,z,l⟩ := p.1.total
        simp [inspect,bind,req,offerOpt,projected (leaf file) w,projected p.1 l,
          evaluate,if_pos (required file),if_pos (earlier p)]
  · rintro ⟨r,h⟩
    obtain ⟨_,req,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨u,base,rfl⟩ := demand_iff.mp req
    obtain ⟨v,a,h⟩ := Option.bind_eq_some.mp h
    obtain ⟨t,b,h⟩ := Option.bind_eq_some.mp h
    refine ⟨u,base,?_,?_⟩
    · rintro f rfl
      obtain ⟨_,hit,rfl⟩ := Option.map_eq_some.mp a
      obtain ⟨_,x,y,⟨img,pr⟩,_,rfl⟩ := offer_iff.mp hit
      refine ⟨_,img,pr,?_⟩
      cases t <;> simp only [evaluate] at h <;> split at h <;>
        first | assumption | contradiction | (split at h <;> first | assumption | contradiction)
    · rintro g rfl
      obtain ⟨_,hit,rfl⟩ := Option.map_eq_some.mp b
      obtain ⟨_,x,y,ok,_,rfl⟩ := offer_iff.mp hit
      refine ⟨_,ok,?_⟩
      simp only [evaluate] at h
      split at h <;> first | assumption | contradiction

end AbiLean.OwnerFiles
