/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportBuild
import AbiLean.RecordAgreement

/-!
# Admission of source releases with an exported object

Each release independently supplies a versioned import, a matching
definition and a reader at the declared LP64 displacement. The entire
symbol must store the initialized object in its file-backed load.
There is no assumption about a cross-release match or any return value.
-/
namespace AbiLean.ExportAgreement
open ExportBuild ExportTables HeaderLex HeaderText HeaderElab
open GnuImage (Raw Image Covers offsetOf)
open SourceProjection (Value Binds)
open RecordAgreement (Stored stored)
open RecordOffset (words)

/-- A single PT_LOAD backs the exact symbol extent. The byte sequence
is taken directly from the original file at its segment-relative offset. -/
def Object (raw : Raw) (lib : Image) (e : Offer) (v : Value) : Prop :=
  ∃ seg ∈ lib.loads, Covers raw seg e.address e.size ∧
    Stored v ((raw.toList.drop (offsetOf seg e.address)).take e.size)

theorem object_iff {raw : Raw} {lib : Image} {e : Offer} {v : Value}
    (profile : DataImage.Profile raw lib) :
    Object raw lib e v ↔
      ∃ bs, GnuImage.read lib e.address e.size = some bs ∧ Stored v bs := by
  have file : lib.raw = raw := by
    obtain ⟨_,_,_,_,_,_,_,eq,_⟩ := profile
    exact eq
  constructor
  · rintro ⟨seg,mem,cov,store⟩
    rw [← file] at cov
    refine ⟨_,?_,store⟩
    rw [GnuImage.read,profile.ordered.locates mem cov]
    simp only [Option.map,GnuImage.slice_eq,file]
  · rintro ⟨bs,read,store⟩
    obtain ⟨seg,hit,rfl⟩ := Option.map_eq_some.mp read
    have tested := List.find?_some hit
    have cov : Covers lib.raw seg e.address e.size := of_decide_eq_true tested
    rw [GnuImage.slice_eq,file] at store
    exact ⟨seg,List.mem_of_find?_eq_some hit,file ▸ cov,store⟩

def Linked (client file : Bytes) (r : Release) : Prop :=
  ∃ u ts h env obj d app lib n e off,
    HeaderClient.Program client u ∧ HeaderTokens r.header ts ∧
    HeaderParse.Grammar ts h ∧ names h = true ∧ Elaborates h env ∧
    RecordBounds.Fits h.defs RecordBounds.ptrdiffMax ∧
    Binds env u.name d ∧ RecordTree.declaration h u.name = some obj ∧
    GnuImage.Profile r.app true app ∧ Imports app n ∧ ExportCPU.Code app n.got off ∧
    DataImage.Profile r.lib lib ∧ Exports lib e ∧ e.address < 4096 ∧
    e.address % 4 = 0 ∧ 4096 ≤ r.lib.size ∧
    n.library = file ∧ e.library = file ∧ n.version = e.version ∧ n.name = e.name ∧
    Object r.lib lib e d.2 ∧ RecordLP64.At h.defs obj.ty u.fields off

def Scope (x : Input) : Prop :=
  Linked x.client x.file x.old ∧ Linked x.client x.file x.replacement

variable {client file : Bytes} {r : Release} {x : Input}

theorem linked_iff : Linked client file r ↔ ∃ p, Admitted client file r p := by
  constructor
  · rintro ⟨u,ts,h,env,obj,d,app,lib,n,e,off,
      prog,lex,g,ok,init,fit,bind,decl,exe,imp,code,so,exp,first,aligned,len,
      need,soname,version,name,store,pos⟩
    obtain ⟨o,visible,val⟩ := RecordTree.typed init bind
    cases Option.some.inj (decl.symm.trans visible)
    obtain ⟨j,path,eq⟩ := (RecordLP64.offset_iff init.1).mp pos
    obtain ⟨answer,sel,_⟩ := RecordOffset.indexed ((RecordLayout.offset_iff init.1 val).mp path)
    obtain ⟨bs,read,bytes⟩ := (object_iff so).mp store
    refine ⟨⟨⟨words d.2,j,answer⟩,⟨n,off⟩,⟨e,bs⟩⟩,?_,
      ⟨app,exe,imp,code⟩,⟨lib,so,exp,first,aligned,len,read⟩,
      need,soname,⟨version,name⟩,eq,bytes.encoded⟩
    exact ⟨u,ts,h,env,d,obj,prog,lex,g,ok,init,fit,bind,decl,val,path,rfl,
      HeaderRaw.select_iff.mpr sel⟩
  · rintro ⟨p,src,caller,provider,need,soname,⟨version,name⟩,off,data⟩
    obtain ⟨u,ts,h,env,d,obj,prog,lex,g,ok,init,fit,bind,decl,_,path,eq,_⟩ := src
    obtain ⟨app,exe,imp,code⟩ := caller
    obtain ⟨lib,so,exp,first,aligned,len,read⟩ := provider
    refine ⟨u,ts,h,env,obj,d,app,lib,p.head.need,p.body.offer,p.head.off,
      prog,lex,g,ok,init,fit,bind,decl,exe,imp,code,so,exp,first,aligned,len,
      need,soname,version,name,(object_iff so).mpr ⟨_,read,?_⟩,
      (RecordLP64.offset_iff init.1).mpr ⟨_,path,off⟩⟩
    rw [data,RecordSource.Row.data,← eq]
    exact stored _

theorem domain : Scope x ↔ Domain x := by
  rw [Scope,linked_iff,linked_iff]
  exact ⟨fun ⟨⟨p,a⟩,⟨q,b⟩⟩ => ⟨⟨p,q⟩,a,b⟩,fun ⟨_,a,b⟩ => ⟨⟨_,a⟩,⟨_,b⟩⟩⟩

theorem accepted : Scope x ↔ ∃ r, check x = some r :=
  domain.trans ExportBuild.domain_iff

end AbiLean.ExportAgreement
