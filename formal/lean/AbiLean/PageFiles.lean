/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageTables
import AbiLean.DataRun
import AbiLean.PagePlacement

/-!
# Linking the fixed reader against the four-page data profile

Only the provider parser changes. The host, the required SONAME, and the
versioned symbol and relocation rules remain those of the fixed reader.
The following facts concern installation before runtime page changes.
-/
namespace AbiLean.PageFiles
open DataFiles (Host Base Data Primary Identity)
open DataPlacement (Bases patches)
open DataPlan (Patch)
open DataExecution (layout)
open RelayFiles (File)

def Supplied (u : Base) (f : File) (d : Data) : Prop :=
  PageImage.Profile f.2 d.img ∧ PageTables.Provider d.img d.info ∧
  d.info.lib.symbols = [d.slot] ∧ Identity u f d

def parseData (u : Base) (f : File) : Option Data := do
  let img ← PageImage.parse f.2
  let info ← PageTables.ownerData img
  let [s] := info.lib.symbols | none
  let d := Data.mk img info s
  if Identity u f d then some d else none

variable {h : Host} {u : Base} {f : File} {d t : Data} {b : Bases} {ps : List Patch}

theorem parseData_iff : parseData u f = some d ↔ Supplied u f d := by
  constructor
  · intro hit
    obtain ⟨i,img,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨p,owner,hit⟩ := Option.bind_eq_some.mp hit
    split at hit
    · rename_i sym single
      obtain ⟨ident,eq⟩ := Option.ite_none_right_eq_some.mp hit
      cases eq
      exact ⟨(PageImage.parse_iff _ _).mp img,(PageTables.owner_iff _ _).mp owner,single,ident⟩
    · contradiction
  · rintro ⟨img,owner,single,ident⟩
    simp only [parseData,bind,(PageImage.parse_iff _ _).mpr img,
      (PageTables.owner_iff _ _).mpr owner,Option.some_bind,single]
    exact if_pos ident

theorem Supplied.unique (a : Supplied u f d) (b : Supplied u f t) : d = t :=
  Option.some.inj ((parseData_iff.mpr a).symm.trans (parseData_iff.mpr b))

theorem Supplied.exported (file : Supplied u f d) : DataLink.Export u d := by
  obtain ⟨_,owner,symbol,_,name,_⟩ := file
  obtain ⟨_,_,_,deps,_⟩ := owner.single
  exact ⟨name,deps,symbol⟩

theorem of_data (file : DataFiles.Supplied u f d) : Supplied u f d :=
  ⟨PageImage.of_data file.1,PageTables.of_data file.1 file.2.1,file.2.2⟩

theorem Supplied.bounds (file : Supplied u f d) :
    PageTables.DataBounds d.img d.slot d.info.addend :=
  file.2.1.bounds (by simp [file.2.2.1])

theorem Supplied.slot (file : Supplied u f d) :
    8192 ≤ d.slot.value ∧ d.slot.value+8 ≤ 12288 ∧ d.slot.value%8 = 0 := by
  obtain ⟨_,lo,hi,align,_⟩ := file.bounds
  exact ⟨lo,hi,align⟩

theorem Supplied.addend (file : Supplied u f d) :
    8192 ≤ d.info.addend ∧ d.info.addend+4 ≤ 16384 := by
  obtain ⟨_,_,_,_,_,lo,hi,_⟩ := file.bounds
  exact ⟨lo,hi⟩

theorem Supplied.total (file : Supplied u f d) :
    ∀ k < 4, PageImage.byte d.img (d.info.addend+k) ≠ none :=
  file.2.1.total file.1

theorem valid (base : Primary h u) (file : Supplied u f d) :
    PagePlacement.Valid (layout u d) := by
  obtain ⟨⟨sizeA,endA,_⟩,⟨sizeB,endB,_⟩⟩ := DataExecution.instructions base
  obtain ⟨_,_,⟨_,caller⟩,_,reader,_⟩ := base
  obtain ⟨⟨_,_,_,_,_,_,a,a',aa⟩,⟨_,_,_,_,_,_,c,c',ca⟩,_,_,_,_,_,_,ne,_⟩ := caller
  obtain ⟨g,g',ga,_⟩ := reader.got_bounds
  obtain ⟨_,s,s',sa,_,v,v',_,apart⟩ := file.bounds
  exact ⟨a,a',aa,c,c',ca,ne,g,g',ga,s,s',sa,v,v',apart,
    show u.symA.value < 4096 by omega,show u.symB.value < 4096 by omega⟩

theorem install_iff (base : Primary h u) (file : Supplied u f d) :
    DataRun.Install u d b ps ↔
      DataAgreement.Bound u d ∧ ps.Perm (patches (layout u d) b) :=
  DataRun.install_export_iff base file.exported (file.2.1.relative (by simp [file.2.2.1]))

end AbiLean.PageFiles
