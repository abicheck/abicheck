/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataTables

/-!
# One versioned GNU ld object import

An ET_EXEC uses its sole Elf64_Rela for GLOB_DAT, with an undefined
global object at dynsym index one. The data DSO defines one object and
an absolute version node, in either order. Both hash tables have one
bucket. All symbol and version addresses are link-time virtual addresses.
Execution, initial slot contents and payload bounds are separate checks.
-/
namespace AbiLean.ExportTables
open DsoLoad (Bytes)
open DsoTables (PlainName elfHash)
open ElfLoad (word)
open GnuImage (Image read writable)
open GnuTables (Tables tag dependencies nameAt verAt required number version soname)
open DataTables (objectIndex objectSymbol OwnerSymbols)

structure Need where
  library : Bytes
  name : Bytes
  version : Bytes
  got : Nat
  deriving DecidableEq, Repr

structure Offer where
  library : Bytes
  name : Bytes
  version : Bytes
  address : Nat
  size : Nat
  deriving DecidableEq, Repr

def appKeys : List Nat :=
  [1,4,5,6,10,11,21,7,8,9,30,0x6ffffffb,0x6ffffffe,0x6fffffff,0x6ffffff0]

def appHash : Bytes := [1,0,0,0,2,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]
def libHash : Bytes := [1,0,0,0,3,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0]

def appTables (i : Image) : Option Tables := do
  let s ← read i (tag i 5) (tag i 10)
  let y ← read i (tag i 6) 48
  let z ← read i (tag i 0x6ffffff0) 4
  let v ← read i (tag i 0x6ffffffe) 32
  return ⟨s,y,z,v⟩

def AppSlices (i : Image) (t : Tables) :=
  read i (tag i 5) (tag i 10) = some t.strings ∧
  read i (tag i 6) 48 = some t.symbols ∧
  read i (tag i 0x6ffffff0) 4 = some t.indices ∧
  read i (tag i 0x6ffffffe) 32 = some t.versions

theorem appTables_iff (i : Image) (t : Tables) : appTables i = some t ↔ AppSlices i t := by
  cases t
  simp [appTables,AppSlices,bind,Option.bind_eq_some,pure,Tables.mk.injEq]
  constructor
  · rintro ⟨_,a,_,b,_,c,_,d,rfl,rfl,rfl,rfl⟩; exact ⟨a,b,c,d⟩
  · rintro ⟨a,b,c,d⟩; exact ⟨_,a,_,b,_,c,_,d,rfl,rfl,rfl,rfl⟩

/-- None of the lookup tables lies in the writable load. -/
def fixed (i : Image) (a n : Nat) :=
  (GnuImage.locate i a n).any fun s => s.flags == 4 || s.flags == 5

abbrev FixedTables (i : Image) (client : Bool) : Prop :=
  fixed i (tag i 4) (if client then 20 else 24) = true ∧
  fixed i (tag i 5) (tag i 10) = true ∧
  fixed i (tag i 6) (if client then 48 else 72) = true ∧
  fixed i (tag i 0x6ffffff0) (if client then 4 else 6) = true ∧
  fixed i (tag i (if client then 0x6ffffffe else 0x6ffffffc))
    (if client then 32 else 56) = true

def request (t : Tables) (rel : Bytes) : Need :=
  ⟨(required t 0).owner,nameAt t 1,(required t 0).version,word rel 0 8⟩

abbrev ClientMetadata (i : Image) (t : Tables) : Prop :=
  i.tags.map Prod.fst = appKeys ∧ tag i 11 = 24 ∧ tag i 21 = 0 ∧
  tag i 8 = 24 ∧ tag i 9 = 24 ∧ tag i 30 = 8 ∧ tag i 0x6ffffffb = 1 ∧
  tag i 0x6fffffff = 1 ∧ t.strings.head? = some 0 ∧ t.strings.getLast? = some 0 ∧
  read i (tag i 4) 20 = some appHash ∧ FixedTables i true ∧ fixed i (tag i 7) 24 = true

/-- One strong version need, with a unique owner, a checked hash,
and exactly the same version index as the imported symbol. -/
abbrev Undefined (i : Image) (t : Tables) : Prop :=
  dependencies i t = [(required t 0).owner] ∧ PlainName (required t 0).owner ∧
  GnuTables.NeedRow i t 0 0 ∧ (required t 0).version ≠ (required t 0).owner ∧
  elfHash (required t 0).version ≠ 0 ∧
  t.symbols.take 24 = List.replicate 24 0 ∧ verAt t 0 = 0 ∧ verAt t 1 = number t 0 ∧
  word t.symbols 28 4 = 0x11 ∧ word t.symbols 32 16 = 0 ∧
  nameAt t 1 ≠ [] ∧ nameAt t 1 ≠ (required t 0).version

/-- Symbol index one, type six, explicit addend zero. Keep the slot
disjoint from the PT_DYNAMIC rows, including DT_DEBUG. -/
abbrev Relocation (i : Image) (rel : Bytes) : Prop :=
  let slot := word rel 0 8
  word rel 8 4 = 6 ∧ word rel 12 4 = 1 ∧ word rel 16 8 = 0 ∧
  slot % 8 = 0 ∧ writable i slot 8 = true ∧
  (GnuImage.select (GnuImage.headers i.raw) 2).all
    (fun d => decide (slot + 8 ≤ d.va ∨ d.va + d.memsz ≤ slot)) = true

instance (i t) : Decidable (ClientMetadata i t) := by unfold ClientMetadata; infer_instance
instance (i t) : Decidable (Undefined i t) := by unfold Undefined; infer_instance

def Imports (i : Image) (n : Need) :=
  ∃ t rel, AppSlices i t ∧ read i (tag i 7) 24 = some rel ∧ ClientMetadata i t ∧
    Undefined i t ∧ Relocation i rel ∧ request t rel = n

def need (i : Image) : Option Need := do
  let t ← appTables i
  let rel ← read i (tag i 7) 24
  if ClientMetadata i t ∧ Undefined i t ∧ Relocation i rel then
    some (request t rel) else none

def provide (i : Image) (t : Tables) : Offer :=
  ⟨soname i t,nameAt t (objectIndex t),version t 28,(objectSymbol t).value,(objectSymbol t).size⟩

/-- No dependencies or relocations in this provider. The two VERDEF
entries are the SONAME base and a distinct public version. -/
abbrev Provider (i : Image) (t : Tables) : Prop :=
  GnuTables.Common i false t ∧ GnuTables.offsets i = [] ∧ FixedTables i false ∧
  tag i 0x6ffffffd = 2 ∧ PlainName (soname i t) ∧ OwnerSymbols i t ∧
  version t 28 ≠ soname i t ∧ elfHash (version t 28) ≠ 0 ∧
  0 < (objectSymbol t).value ∧ 0 < (objectSymbol t).size

instance (i t) : Decidable (Provider i t) := by unfold Provider; infer_instance

def Exports (i : Image) (e : Offer) :=
  ∃ t, GnuTables.Slices i false t ∧ Provider i t ∧ provide i t = e

def offer (i : Image) : Option Offer := do
  let t ← GnuTables.chunks i false
  if Provider i t then some (provide i t) else none

variable {i : Image} {n : Need} {e : Offer}

theorem need_iff : need i = some n ↔ Imports i n := by
  simp only [need,bind,Option.bind_eq_some,appTables_iff,
    Option.ite_none_right_eq_some,Option.some.injEq,Imports]
  constructor
  · rintro ⟨t,a,r,b,⟨c,d,f⟩,eq⟩; exact ⟨t,r,a,b,c,d,f,eq⟩
  · rintro ⟨t,r,a,b,c,d,f,eq⟩; exact ⟨t,a,r,b,⟨c,d,f⟩,eq⟩

theorem offer_iff : offer i = some e ↔ Exports i e := by
  simp only [offer,bind,Option.bind_eq_some,GnuTables.chunks_iff,
    Option.ite_none_right_eq_some,Option.some.injEq,Exports]

theorem Imports.got (ok : Imports i n) :
    n.got % 8 = 0 ∧ writable i n.got 8 = true := by
  obtain ⟨_,_,_,_,_,_,⟨_,_,_,align,write,_⟩,rfl⟩ := ok
  exact ⟨align,write⟩

theorem Exports.size (ok : Exports i e) : 0 < e.size := by
  obtain ⟨_,_,⟨_,_,_,_,_,_,_,_,_,size⟩,rfl⟩ := ok
  exact size

/-- Follow the actual DT_HASH chain, bounded by the two supported
non-null rows. An invalid link or an unterminated chain has no result. -/
def chain (h : Bytes) : Nat → Nat → Option (List Nat)
  | 0, k => if k = 0 then some [] else none
  | fuel+1, k =>
    if k = 0 then some []
    else if k < word h 4 4 then
      (chain h fuel (word h (8 + 4 * (word h 0 4 + k)) 4)).map (k :: ·)
    else none

def candidates (h key : Bytes) : Option (List Nat) :=
  let bucket := elfHash key % word h 0 4
  chain h 2 (word h (8 + 4*bucket) 4)

def lookup (t : Tables) (h key : Bytes) : Option Nat :=
  (candidates h key).bind fun ids => ids.find? fun k => nameAt t k == key

theorem app_chain (key : Bytes) : candidates appHash key = some [1] := by
  rw [candidates,show word appHash 0 4 = 1 by decide +kernel,Nat.mod_one]
  decide +kernel

theorem lib_chain (key : Bytes) : candidates libHash key = some [2,1] := by
  rw [candidates,show word libHash 0 4 = 1 by decide +kernel,Nat.mod_one]
  decide +kernel

theorem Imports.glob_dat (ok : Imports i n) :
    ∃ t h rel, AppSlices i t ∧ read i (tag i 4) 20 = some h ∧
      read i (tag i 7) 24 = some rel ∧
      word rel 0 8 = n.got ∧ word rel 8 4 = 6 ∧ word rel 12 4 = 1 ∧ word rel 16 8 = 0 ∧
      word t.symbols 28 4 = 0x11 ∧ verAt t 1 = number t 0 ∧
      lookup t h n.name = some 1 ∧ word t.versions 16 4 = elfHash n.version := by
  obtain ⟨t,rel,slices,raw,meta,undef,reloc,rfl⟩ := ok
  obtain ⟨_,_,_,_,_,_,_,_,_,_,hash,_⟩ := meta
  obtain ⟨_,_,ver,_,_,_,_,idx,info,_⟩ := undef
  obtain ⟨_,_,_,_,_,_,_,val,_⟩ := ver
  obtain ⟨kind,sym,addend,_⟩ := reloc
  exact ⟨t,appHash,rel,slices,hash,raw,rfl,kind,sym,addend,info,idx,
    by simp [lookup,app_chain,request],val⟩

def Defined (t : Tables) (e : Offer) (k : Nat) : Prop :=
  k ∈ [2,1] ∧ nameAt t k = e.name ∧
  word t.symbols (24*k+4) 2 = 0x11 ∧
  0 < word t.symbols (24*k+6) 2 ∧ word t.symbols (24*k+6) 2 < 0xff00 ∧
  word t.symbols (24*k+8) 8 = e.address ∧ word t.symbols (24*k+16) 8 = e.size ∧
  word t.versions 32 2 = verAt t k ∧ version t 28 = e.version ∧
  word t.versions 36 4 = elfHash e.version

/-- The absolute version node may come first in the bucket. It has
the version's own name, so every other key selects just the object
or misses. No fixed ordering of the two non-null symbols is needed. -/
theorem Exports.symbol (ok : Exports i e) :
    ∃ t h k, GnuTables.Slices i false t ∧ read i (tag i 4) 24 = some h ∧
      Defined t e k ∧ ∀ key, key ≠ e.version →
        lookup t h key = (if key = e.name then some k else none) := by
  obtain ⟨t,raw,rules,rfl⟩ := ok
  obtain ⟨common,_,_,_,_,rows,_⟩ := rules
  obtain ⟨_,_,_,_,hash,_⟩ := common
  obtain ⟨_,_,ver,_,_,_,_,_,_,node,_,_,info,lo,hi⟩ := rows
  obtain ⟨_,_,idx,_,vhash,_⟩ := ver
  have order : objectIndex t = 1 ∨ objectIndex t = 2 := by
    unfold objectIndex
    split <;> simp
  refine ⟨t,libHash,objectIndex t,raw,hash,
    ⟨by simpa [or_comm] using order,rfl,info,lo,hi,rfl,rfl,idx,rfl,vhash⟩,?_⟩
  intro key other
  change key ≠ version t 28 at other
  have miss : (nameAt t (3-objectIndex t) == key) = false := by
    simp [node,Ne.symm other]
  rw [lookup,lib_chain]
  change [2,1].find? (fun k => nameAt t k == key) =
    (if key = nameAt t (objectIndex t) then some (objectIndex t) else none)
  rcases order with eq | eq
  · rw [eq] at miss ⊢
    change (nameAt t 2 == key) = false at miss
    by_cases same : key = nameAt t 1
    · subst key; simp [List.find?,miss]
    · have no : (nameAt t 1 == key) = false := by simp [Ne.symm same]
      simp [same,List.find?,miss,no]
  · rw [eq] at miss ⊢
    change (nameAt t 1 == key) = false at miss
    by_cases same : key = nameAt t 2
    · subst key; simp [List.find?]
    · have no : (nameAt t 2 == key) = false := by simp [Ne.symm same]
      simp [same,List.find?,miss,no]

theorem Exports.resolution (ok : Exports i e) {c : Image}
    (ask : Imports c n) (version : n.version = e.version) :
    ∃ t h k, GnuTables.Slices i false t ∧ read i (tag i 4) 24 = some h ∧
      Defined t e k ∧ lookup t h n.name = (if n.name = e.name then some k else none) := by
  have distinct : n.name ≠ n.version := by
    obtain ⟨_,_,_,_,_,⟨_,_,_,_,_,_,_,_,_,_,_,diff⟩,_,rfl⟩ := ask
    exact diff
  obtain ⟨t,h,k,slices,hash,row,search⟩ := ok.symbol
  rw [version] at distinct
  exact ⟨t,h,k,slices,hash,row,search n.name distinct⟩

/-- A strong requirement can match either listed VERDEF by both its hash
and its name. Testing only the numeric hash would be insufficient. -/
def HasVersion (app lib : Tables) : Prop :=
  ∃ row ∈ [0,28], word app.versions 16 4 = word lib.versions (row+8) 4 ∧
    (required app 0).version = version lib row

/-- After matching the library, a client cannot accidentally satisfy its
version need with the SONAME base record. The version indices are local
to each file and need not be equal. -/
theorem Exports.admission (ok : Exports i e) {c : Image}
    (ask : Imports c n) (same : n.library = e.library) :
    ∃ a b, AppSlices c a ∧ GnuTables.Slices i false b ∧
      (HasVersion a b ↔ n.version = e.version) := by
  obtain ⟨a,_,left,_,_,undef,_,rfl⟩ := ask
  obtain ⟨b,right,provider,rfl⟩ := ok
  obtain ⟨_,_,need,distinct,_⟩ := undef
  obtain ⟨_,_,_,_,_,_,_,hash,_⟩ := need
  obtain ⟨_,_,_,_,_,⟨_,base,row,_⟩,_⟩ := provider
  obtain ⟨_,_,_,_,exportHash,_⟩ := row
  change (required a 0).owner = soname i b at same
  refine ⟨a,b,left,right,?_⟩
  change HasVersion a b ↔ (required a 0).version = version b 28
  constructor
  · rintro ⟨k,mem,_,name⟩
    rcases List.mem_cons.mp mem with rfl | last
    · exact (distinct (name.trans (base.trans same.symm))).elim
    · cases List.mem_singleton.mp last
      exact name
  · intro eq
    exact ⟨28,by simp,hash.trans ((congrArg elfHash eq).trans exportHash.symm),eq⟩

end AbiLean.ExportTables
