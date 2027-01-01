/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportCPU
import AbiLean.ExportMemory
import AbiLean.ExportParse
import AbiLean.RecordSource
import AbiLean.HeaderCheck

/-!
# Versioned objects provided by a DSO

The object, relocation and displacement are decoded independently.
Membership relates the *whole* exported object to initializer order. It
does not ask what a program returns, even for the original provider.
-/
namespace AbiLean.ExportBuild
open DsoLoad (Bytes)
open GnuImage (Raw Image)
open ExportTables
open RecordSource (Row Source)

structure Head where
  need : Need
  off : Nat
  deriving DecidableEq, Repr

structure Body where
  offer : Offer
  data : Bytes
  deriving DecidableEq, Repr

def Client (raw : Raw) (h : Head) :=
  ∃ i, GnuImage.Profile raw true i ∧ Imports i h.need ∧ ExportCPU.Code i h.need.got h.off

def Provider (raw : Raw) (b : Body) :=
  ∃ i, DataImage.Profile raw i ∧ Exports i b.offer ∧ b.offer.address < 4096 ∧
    b.offer.address % 4 = 0 ∧ 4096 ≤ raw.size ∧
    GnuImage.read i b.offer.address b.offer.size = some b.data

def scanApp (raw : Raw) : Option Head := do
  let (i,n) ← ExportParse.app raw
  return ⟨n,← ExportCPU.decode i n.got⟩

def scanLib (raw : Raw) : Option Body := do
  let (i,e) ← ExportParse.lib raw
  guard (e.address < 4096 ∧ e.address % 4 = 0 ∧ 4096 ≤ raw.size)
  return ⟨e,← GnuImage.read i e.address e.size⟩

variable {raw : Raw} {h : Head} {b : Body}

theorem scanApp_iff : scanApp raw = some h ↔ Client raw h := by
  simp only [scanApp,bind,Option.bind_eq_some,pure,Option.some.injEq]
  constructor
  · rintro ⟨⟨i,n⟩,p,o,d,rfl⟩
    obtain ⟨a,s⟩ := ExportParse.app_iff.mp p
    exact ⟨i,a,s,ExportCPU.decode_iff.mp d⟩
  · rintro ⟨i,a,s,d⟩
    exact ⟨_,ExportParse.app_iff.mpr ⟨a,s⟩,_,ExportCPU.decode_iff.mpr d,rfl⟩

theorem scanLib_iff : scanLib raw = some b ↔ Provider raw b := by
  simp only [scanLib,bind,Option.bind_eq_some,guard,Alternative.failure,pure,
    Option.ite_none_right_eq_some,Option.some.injEq]
  constructor
  · rintro ⟨⟨i,e⟩,p,_,⟨⟨lt,aligned,len⟩,_⟩,bs,d,rfl⟩
    obtain ⟨a,s⟩ := ExportParse.lib_iff.mp p
    exact ⟨i,a,s,lt,aligned,len,d⟩
  · rintro ⟨i,a,s,lt,aligned,len,d⟩
    exact ⟨_,ExportParse.lib_iff.mpr ⟨a,s⟩,(),⟨⟨lt,aligned,len⟩,trivial⟩,_,d,rfl⟩

theorem Provider.extent (ok : Provider raw b) :
    b.data.length = b.offer.size ∧ b.offer.address + b.offer.size ≤ 4096 := by
  obtain ⟨_,profile,_,lt,_,_,read⟩ := ok
  have fit := ExportMemory.origin profile lt read
  exact ⟨fit.1,fit.2.1⟩

structure Release where
  header : Bytes
  app : Raw
  lib : Raw
  deriving DecidableEq

structure Input where
  client : Bytes
  file : Bytes
  old : Release
  replacement : Release
  deriving DecidableEq

structure Entry where
  row : Row
  head : Head
  body : Body
  deriving Repr, DecidableEq

structure Report where
  old : Entry
  replacement : Entry
  deriving Repr, DecidableEq

def Matches (h : Head) (b : Body) :=
  h.need.version = b.offer.version ∧ h.need.name = b.offer.name

instance (h : Head) (b : Body) : Decidable (Matches h b) := by unfold Matches; infer_instance

def Agrees (file : Bytes) (s : Row) (h : Head) (b : Body) :=
  h.need.library = file ∧ b.offer.library = file ∧ Matches h b ∧ h.off = s.off ∧ b.data = s.data

instance (f : Bytes) (s : Row) (h : Head) (b : Body) : Decidable (Agrees f s h b) := by
  unfold Agrees; infer_instance

structure Admitted (client file : Bytes) (r : Release) (p : Entry) : Prop where
  source : Source client r.header p.row
  caller : Client r.app p.head
  provider : Provider r.lib p.body
  same : Agrees file p.row p.head p.body

def Checks (x : Input) (r : Report) :=
  Admitted x.client x.file x.old r.old ∧ Admitted x.client x.file x.replacement r.replacement

def Domain (x : Input) := ∃ r, Checks x r

def matchFiles (client file : Bytes) (r : Release) : Option Entry := do
  let s ← RecordSource.derive client r.header
  let a ← scanApp r.app
  let d ← scanLib r.lib
  if Agrees file s a d then some ⟨s,a,d⟩ else none

def check (x : Input) : Option Report := do
  return ⟨← matchFiles x.client x.file x.old,← matchFiles x.client x.file x.replacement⟩

variable {client file : Bytes} {s : Release} {p : Entry} {x : Input} {r : Report}

theorem match_iff : matchFiles client file s = some p ↔ Admitted client file s p := by
  simp only [matchFiles,bind,Option.bind_eq_some,Option.ite_none_right_eq_some,
    Option.some.injEq,RecordSource.derive_iff,scanApp_iff,scanLib_iff]
  exact ⟨fun ⟨_,src,_,a,_,d,ok,eq⟩ => eq ▸ Admitted.mk src a d ok,
    fun ok => ⟨_,ok.source,_,ok.caller,_,ok.provider,ok.same,rfl⟩⟩

theorem check_iff : check x = some r ↔ Checks x r := by
  simp only [check,bind,Option.bind_eq_some,pure,Option.some.injEq,match_iff]
  exact ⟨fun ⟨_,a,_,b,eq⟩ => eq ▸ And.intro a b,
    fun h => ⟨_,h.1,_,h.2,rfl⟩⟩

theorem domain_iff : Domain x ↔ ∃ r, check x = some r := by simp only [Domain,check_iff]

theorem Admitted.extent (ok : Admitted client file s p) :
    p.body.offer.size = 4 * p.row.cells.length := by
  rw [← ok.provider.extent.1,ok.same.2.2.2.2,RecordSource.Row.data,RecordBytes.size]

end AbiLean.ExportBuild
