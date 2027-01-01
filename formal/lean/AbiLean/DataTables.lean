/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayTables

/-!
# Versioned data imports and pointer initializers

One GNU ld reader exports a function and imports an object via GLOB_DAT.
One data provider exports a pointer initialized by a symbol-free RELATIVE
relocation. Both records use explicit RELA addends. The file word at the
destination is deliberately not a source of that addend. All addresses in
this module are link-time virtual addresses, before applying a load bias.
-/
namespace AbiLean.DataTables
open DsoLoad (Bytes)
open DsoTables (PlainName)
open GnuImage (Image read writable)
open ElfLoad (word)
open GnuTables (Tables tag dependencies nameAt verAt version soname DefRow)
open NeededBinding (Library Definition)
open RelayTables (Rows Relay Roles Versions Code HashOK content)

structure Owner where
  lib : Library
  addend : Nat
  deriving Repr, DecidableEq

def readerKeys : List Nat :=
  [1,14,4,5,6,10,11,7,8,9,0x6ffffffc,0x6ffffffd,30,0x6ffffffb,0x6ffffffe,0x6fffffff,0x6ffffff0]

def ownerKeys : List Nat :=
  [14,4,5,6,10,11,7,8,9,0x6ffffffc,0x6ffffffd,30,0x6ffffffb,0x6ffffff0,0x6ffffff9]

/-- Both objects have exactly one Elf64_Rela at DT_RELA, no PLT
relocations, eager binding, a null symbol and a bounded string table. -/
abbrev Common (i : Image) (t : Tables) : Prop :=
  tag i 11 = 24 ∧ tag i 8 = 24 ∧ tag i 9 = 24 ∧
  tag i 30 = 8 ∧ tag i 0x6ffffffb = 1 ∧ tag i 0x6ffffffd = 2 ∧
  t.strings.head? = some 0 ∧ t.strings.getLast? = some 0 ∧
  PlainName (soname i t) ∧ t.symbols.take 24 = List.replicate 24 0 ∧ verAt t 0 = 0

/-- The reader has four symbols and one version need, just like the
function relay. Its relocation comes from DT_RELA instead of DT_JMPREL. -/
def rows (i : Image) : Option Rows := do
  let s ← read i (tag i 5) (tag i 10)
  let y ← read i (tag i 6) 96
  let z ← read i (tag i 0x6ffffff0) 8
  let d ← read i (tag i 0x6ffffffc) 56
  let v ← read i (tag i 0x6ffffffe) 32
  let j ← read i (tag i 7) 24
  let h ← read i (tag i 4) 36
  return ⟨⟨s,y,z,d⟩,v,j,h⟩

def ReaderSlices (i : Image) (r : Rows) : Prop :=
  read i (tag i 5) (tag i 10) = some r.defs.strings ∧
  read i (tag i 6) 96 = some r.defs.symbols ∧
  read i (tag i 0x6ffffff0) 8 = some r.defs.indices ∧
  read i (tag i 0x6ffffffc) 56 = some r.defs.versions ∧
  read i (tag i 0x6ffffffe) 32 = some r.needs ∧
  read i (tag i 7) 24 = some r.relocation ∧
  read i (tag i 4) 36 = some r.hash

theorem rows_iff (i : Image) (r : Rows) : rows i = some r ↔ ReaderSlices i r := by
  rcases r with ⟨⟨s,y,z,d⟩,v,j,h⟩
  simp [rows,ReaderSlices,bind,Option.bind_eq_some,pure,Tables.mk.injEq,Rows.mk.injEq]
  constructor
  · rintro ⟨_,a,_,b,_,c,_,d,_,e,_,f,_,g,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl,rfl⟩
    exact ⟨a,b,c,d,e,f,g⟩
  · rintro ⟨a,b,c,d,e,f,g⟩
    exact ⟨_,a,_,b,_,c,_,d,_,e,_,f,_,g,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl,rfl⟩

/-- Global default-visible imported STT_OBJECT, absolute version node,
and a defined global STT_FUNC. The relocation supplies the import index. -/
abbrev ReaderSymbols (r : Rows) : Prop :=
  word r.defs.symbols (24*r.imp+4) 4 = 0x11 ∧ word r.defs.symbols (24*r.imp+8) 16 = 0 ∧
  word r.defs.symbols (24*r.node+4) 4 = 0xfff10011 ∧
  word r.defs.symbols (24*r.node+8) 16 = 0 ∧ nameAt r.defs r.node = version r.defs 28 ∧
  word r.defs.symbols (24*r.fn+4) 2 = 0x12 ∧ 0 < word r.defs.symbols (24*r.fn+6) 2 ∧
  word r.defs.symbols (24*r.fn+6) 2 < 0xff00 ∧
  r.symbol.key.name ≠ [] ∧ r.symbol.key.name ≠ version r.defs 28 ∧
  r.request.key.name ≠ [] ∧ r.request.key.name ≠ r.req.version ∧
  r.request.key.name ≠ version r.defs 28 ∧ r.request.key.name ≠ r.symbol.key.name

abbrev Got (i : Image) (slot : Nat) : Prop :=
  4096 ≤ slot ∧ slot + 8 ≤ 8192 ∧ slot % 8 = 0 ∧ writable i slot 8 = true

abbrev ReaderRules (i : Image) (r : Rows) : Prop :=
  i.tags.map Prod.fst = readerKeys ∧ Common i r.defs ∧ tag i 0x6fffffff = 1 ∧
  dependencies i r.defs = [r.req.owner] ∧ PlainName r.req.owner ∧ HashOK r.defs r.hash ∧
  Roles r ∧ Versions i r ∧ ReaderSymbols r ∧ Code i r.symbol ∧
  word r.relocation 8 4 = 6 ∧ word r.relocation 16 8 = 0 ∧ Got i r.request.got

instance (i t) : Decidable (Common i t) := by unfold Common; infer_instance
instance (r) : Decidable (ReaderSymbols r) := by unfold ReaderSymbols; infer_instance

def readerData (i : Image) : Option Relay := do
  let r ← rows i
  if ReaderRules i r then some (content i r) else none

def Reader (i : Image) (d : Relay) : Prop :=
  ∃ r, ReaderSlices i r ∧ ReaderRules i r ∧ content i r = d

theorem reader_iff (i : Image) (d : Relay) : readerData i = some d ↔ Reader i d := by
  simp only [readerData,bind,Option.bind_eq_some,rows_iff,
    Option.ite_none_right_eq_some,Option.some.injEq,Reader]

/-- Both non-null rows are STT_OBJECT. Identify the version node by
SHN_ABS, so either ordering of the two symbols is accepted. -/
def objectIndex (t : Tables) := if word t.symbols 28 4 = 0xfff10011 then 2 else 1

def objectSymbol (t : Tables) : Definition :=
  let idx := objectIndex t
  ⟨⟨nameAt t idx,version t 28⟩,word t.symbols (24*idx+8) 8,word t.symbols (24*idx+16) 8⟩

def owner (i : Image) (t : Tables) (rel : Bytes) : Owner :=
  ⟨⟨soname i t,dependencies i t,[version t 28],[objectSymbol t]⟩,word rel 16 8⟩

abbrev OwnerSymbols (i : Image) (t : Tables) : Prop :=
  let idx := objectIndex t
  let node := 3-idx
  let v := verAt t idx
  DefRow t 0 1 1 28 ∧ version t 0 = soname i t ∧
  DefRow t 28 0 v 0 ∧ version t 28 ≠ [] ∧ 1 < v ∧ v < 0x8000 ∧ verAt t node = v ∧
  word t.symbols (24*node+4) 4 = 0xfff10011 ∧ word t.symbols (24*node+8) 16 = 0 ∧
  nameAt t node = version t 28 ∧ nameAt t idx ≠ [] ∧ nameAt t idx ≠ version t 28 ∧
  word t.symbols (24*idx+4) 2 = 0x11 ∧ 0 < word t.symbols (24*idx+6) 2 ∧
  word t.symbols (24*idx+6) 2 < 0xff00

/-- The data words follow the second page occupied by RELRO. The
relocated pointer and the selected uint32 must be distinct byte ranges. -/
abbrev DataBounds (i : Image) (s : Definition) (addend : Nat) : Prop :=
  s.size = 8 ∧ 8192 ≤ s.value ∧ s.value + 8 ≤ 12288 ∧ s.value % 8 = 0 ∧
  writable i s.value 8 = true ∧ 8192 ≤ addend ∧ addend + 4 ≤ 12288 ∧
  addend % 4 = 0 ∧ writable i addend 4 = true ∧
  (s.value + 8 ≤ addend ∨ addend + 4 ≤ s.value)

/-- Symbol metadata and RELA parsing are shared. The memory policy for
the destination and pointee can vary with the supported mapping. -/
abbrev OwnerRulesFor (fits : Definition → Nat → Prop)
    (i : Image) (t : Tables) (rel : Bytes) : Prop :=
  i.tags.map Prod.fst = ownerKeys ∧ Common i t ∧ tag i 0x6ffffff9 = 1 ∧
  dependencies i t = [] ∧
  read i (tag i 4) 24 = some [1,0,0,0,3,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0] ∧
  OwnerSymbols i t ∧ word rel 0 8 = (objectSymbol t).value ∧ word rel 8 8 = 8 ∧
  word rel 16 8 < 2^63 ∧ fits (objectSymbol t) (word rel 16 8)

instance (i t) : Decidable (OwnerSymbols i t) := by unfold OwnerSymbols; infer_instance

def ownerDataFor (fits : Definition → Nat → Prop)
    [∀ s a, Decidable (fits s a)] (i : Image) : Option Owner := do
  let t ← GnuTables.chunks i false
  let rel ← read i (tag i 7) 24
  if OwnerRulesFor fits i t rel then some (owner i t rel) else none

def ProviderFor (fits : Definition → Nat → Prop) (i : Image) (d : Owner) : Prop :=
  ∃ t rel, GnuTables.Slices i false t ∧ read i (tag i 7) 24 = some rel ∧
    OwnerRulesFor fits i t rel ∧ owner i t rel = d

theorem ownerFor_iff (fits : Definition → Nat → Prop) [∀ s a, Decidable (fits s a)]
    (i : Image) (d : Owner) : ownerDataFor fits i = some d ↔ ProviderFor fits i d := by
  simp only [ownerDataFor,bind,Option.bind_eq_some,GnuTables.chunks_iff,
    Option.ite_none_right_eq_some,Option.some.injEq,ProviderFor]
  constructor
  · rintro ⟨t,slices,rel,h,ok,eq⟩
    exact ⟨t,rel,slices,h,ok,eq⟩
  · rintro ⟨t,rel,slices,h,ok,eq⟩
    exact ⟨t,slices,rel,h,ok,eq⟩

abbrev OwnerRules (i : Image) := OwnerRulesFor (DataBounds i) i
def ownerData (i : Image) := ownerDataFor (DataBounds i) i
def Provider (i : Image) (p : Owner) := ProviderFor (DataBounds i) i p

theorem owner_iff (i : Image) (d : Owner) : ownerData i = some d ↔ Provider i d :=
  ownerFor_iff (DataBounds i) i d

variable {i : Image} {d : Relay} {p : Owner} {fits : Definition → Nat → Prop}

theorem Reader.single (valid : Reader i d) :
    ∃ s, d.lib.symbols = [s] ∧ d.lib.versions = [s.key.version] ∧ Code i s ∧
      s.key.name ≠ d.request.key.name := by
  obtain ⟨r,_,⟨_,_,_,_,_,_,_,_,symbols,code,_⟩,rfl⟩ := valid
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,distinct⟩ := symbols
  exact ⟨r.symbol,rfl,rfl,code,Ne.symm distinct⟩

theorem Reader.needed (valid : Reader i d) : d.lib.needed = [d.requirement.owner] := by
  obtain ⟨_,_,⟨_,_,_,one,_⟩,rfl⟩ := valid
  exact one

theorem Reader.version_eq (valid : Reader i d) :
    d.request.key.version = d.requirement.version := by
  obtain ⟨_,_,_,rfl⟩ := valid
  rfl

theorem Reader.got_bounds (valid : Reader i d) :
    4096 ≤ d.request.got ∧ d.request.got + 8 ≤ 8192 ∧ d.request.got % 8 = 0 ∧
      writable i d.request.got 8 = true := by
  obtain ⟨_,_,⟨_,_,_,_,_,_,_,_,_,_,_,_,bounds⟩,rfl⟩ := valid
  exact bounds

/-- R_X86_64_GLOB_DAT with a zero addend, referencing the undefined global
object identified by the high half of r_info and the corresponding VERSYM. -/
theorem Reader.glob_dat (valid : Reader i d) :
    ∃ r, ReaderSlices i r ∧ content i r = d ∧
      word r.relocation 0 8 = d.request.got ∧ word r.relocation 8 4 = 6 ∧
      word r.relocation 16 8 = 0 ∧ r.imp ∈ [3,2,1] ∧
      word r.defs.symbols (24*r.imp+4) 4 = 0x11 ∧
      verAt r.defs r.imp = word r.needs 22 2 ∧
      ∃ xs, RelayTables.walk r.hash (RelayTables.bucket r.defs r.imp) = some xs ∧ r.imp ∈ xs := by
  obtain ⟨r,reads,⟨_,_,_,_,_,hash,roles,versions,symbols,_,kind,zero,_⟩,rfl⟩ := valid
  obtain ⟨_,_,_,_,_,_,_,_,idx,_⟩ := versions
  exact ⟨r,reads,rfl,rfl,kind,zero,roles.1,symbols.1,idx,RelayTables.hash_reaches hash roles.1⟩

theorem ProviderFor.single (valid : ProviderFor fits i p) :
    ∃ s, p.lib.symbols = [s] ∧ p.lib.versions = [s.key.version] ∧
      p.lib.needed = [] ∧ fits s p.addend := by
  obtain ⟨t,_,_,_,⟨_,_,_,noDeps,_,_,_,_,_,bounds⟩,rfl⟩ := valid
  exact ⟨objectSymbol t,rfl,rfl,noDeps,bounds⟩

theorem ProviderFor.bounds (valid : ProviderFor fits i p) {s : Definition}
    (mem : s ∈ p.lib.symbols) : fits s p.addend := by
  obtain ⟨_,syms,_,_,bounds⟩ := valid.single
  rw [syms] at mem
  exact (List.mem_singleton.mp mem).symm ▸ bounds

theorem Provider.single (valid : Provider i p) :
    ∃ s, p.lib.symbols = [s] ∧ p.lib.versions = [s.key.version] ∧
      p.lib.needed = [] ∧ s.size = 8 := by
  obtain ⟨s,syms,versions,deps,bounds⟩ := ProviderFor.single valid
  exact ⟨s,syms,versions,deps,bounds.1⟩

theorem Provider.bounds (valid : Provider i p) {s : Definition} (mem : s ∈ p.lib.symbols) :
    s.size = 8 ∧ 8192 ≤ s.value ∧ s.value + 8 ≤ 12288 ∧ s.value % 8 = 0 ∧
    writable i s.value 8 = true ∧ 8192 ≤ p.addend ∧ p.addend + 4 ≤ 12288 ∧
    p.addend % 4 = 0 ∧ writable i p.addend 4 = true ∧
    (s.value + 8 ≤ p.addend ∨ p.addend + 4 ≤ s.value) :=
  ProviderFor.bounds valid mem

/-- Reading the whole r_info word verifies both symbol index zero and
type R_X86_64_RELATIVE. The explicit signed addend is nonnegative. -/
theorem ProviderFor.relative (valid : ProviderFor fits i p) {s : Definition}
    (mem : s ∈ p.lib.symbols) :
    ∃ rel, read i (tag i 7) 24 = some rel ∧ word rel 0 8 = s.value ∧
      word rel 8 8 = 8 ∧ word rel 16 8 = p.addend ∧ p.addend < 2^63 := by
  obtain ⟨_,rel,_,hit,⟨_,_,_,_,_,_,slot,info,positive,_⟩,rfl⟩ := valid
  cases List.mem_singleton.mp mem
  exact ⟨rel,hit,slot,info,rfl,positive⟩

theorem Provider.relative (valid : Provider i p) {s : Definition} (mem : s ∈ p.lib.symbols) :
    ∃ rel, read i (tag i 7) 24 = some rel ∧ word rel 0 8 = s.value ∧
      word rel 8 8 = 8 ∧ word rel 16 8 = p.addend ∧ p.addend < 2^63 :=
  ProviderFor.relative valid mem

end AbiLean.DataTables
