/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.GnuImage
import AbiLean.NeededBinding

/-!
# Versioned GNU ld objects with multiple DT_NEEDED entries

This profile has the dynamic layout produced by ld.bfd with SysV hash,
eager binding and two imported functions in the executable. A DSO has
one ordinary function and the absolute symbol for its version node, in
either order. Section headers play no part in the checks.
-/
namespace AbiLean.GnuTables
open DsoLoad (Bytes)
open DsoTables (PlainName elfHash)
open ElfLoad (word)
open GnuImage (Image read executable writable)
open NeededBinding

/-- All tags except DT_NEEDED occur exactly once in the checked sequence.
Missing-tag defaults can only occur on rejected vectors. -/
def tag (i : Image) (key : Nat) : Nat := (i.tags.lookup key).getD 0
def offsets (i : Image) : List Nat := (i.tags.filter (·.1 == 1)).map Prod.snd

def keys (client : Bool) : List Nat :=
  if client then [4,5,6,10,11,21,3,2,20,23,30,0x6ffffffb,0x6ffffffe,0x6fffffff,0x6ffffff0]
  else [14,4,5,6,10,11,0x6ffffffc,0x6ffffffd,30,0x6ffffffb,0x6ffffff0]

def str (table : Bytes) (idx : Nat) : Bytes := (table.drop idx).takeWhile (· != 0)

structure Tables where
  strings : Bytes
  symbols : Bytes
  indices : Bytes
  versions : Bytes
  deriving Repr, DecidableEq

def chunks (i : Image) (client : Bool) : Option Tables := do
  let s ← read i (tag i 5) (tag i 10)
  let y ← read i (tag i 6) 72
  let z ← read i (tag i 0x6ffffff0) 6
  let v ← read i (tag i (if client then 0x6ffffffe else 0x6ffffffc)) (if client then 64 else 56)
  return ⟨s,y,z,v⟩

def Slices (i : Image) (client : Bool) (t : Tables) : Prop :=
  read i (tag i 5) (tag i 10) = some t.strings ∧
  read i (tag i 6) 72 = some t.symbols ∧
  read i (tag i 0x6ffffff0) 6 = some t.indices ∧
  read i (tag i (if client then 0x6ffffffe else 0x6ffffffc)) (if client then 64 else 56) =
    some t.versions

theorem chunks_iff (i : Image) (client : Bool) (t : Tables) :
    chunks i client = some t ↔ Slices i client t := by
  cases t
  simp [chunks,Slices,bind,Option.bind_eq_some,pure,Tables.mk.injEq]
  constructor
  · rintro ⟨_,a,_,b,_,c,_,d,rfl,rfl,rfl,rfl⟩; exact ⟨a,b,c,d⟩
  · rintro ⟨a,b,c,d⟩; exact ⟨_,a,_,b,_,c,_,d,rfl,rfl,rfl,rfl⟩

def dependencies (i : Image) (t : Tables) := (offsets i).map (str t.strings)

/-- One bucket with chain 2 → 1 → 0 covers both non-null symbols.
Every string lookup stays within a bounded, NUL-terminated slice. -/
abbrev Common (i : Image) (client : Bool) (t : Tables) : Prop :=
  i.tags.map Prod.fst = List.replicate (offsets i).length 1 ++ keys client ∧
  tag i 11 = 24 ∧ tag i 30 = 8 ∧ tag i 0x6ffffffb = 1 ∧
  read i (tag i 4) 24 = some [1,0,0,0,3,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0] ∧
  t.strings.head? = some 0 ∧ t.strings.getLast? = some 0 ∧
  (dependencies i t).all (fun x => decide (PlainName x)) = true ∧
  t.symbols.take 24 = List.replicate 24 0 ∧ word t.indices 0 2 = 0

def nameAt (t : Tables) (idx : Nat) := str t.strings (word t.symbols (24*idx) 4)
def verAt (t : Tables) (idx : Nat) := word t.indices (2*idx) 2

/-- With no hidden or weak versions, each VERSYM identifies one of two
separate version requirements. The names may be equal across files. -/
def required (t : Tables) (a : Nat) : Requirement :=
  ⟨str t.strings (word t.versions (a+4) 4), str t.strings (word t.versions (a+24) 4)⟩

def number (t : Tables) (a : Nat) := word t.versions (a+22) 2

abbrev NeedRow (i : Image) (t : Tables) (a next : Nat) : Prop :=
  word t.versions a 4 = 65537 ∧ word t.versions (a+8) 4 = 16 ∧
  word t.versions (a+12) 4 = next ∧ word t.versions (a+20) 2 = 0 ∧
  word t.versions (a+28) 4 = 0 ∧ (required t a).owner ∈ dependencies i t ∧
  (required t a).version ≠ [] ∧ word t.versions (a+16) 4 = elfHash (required t a).version ∧
  1 < number t a ∧ number t a < 0x8000

def importAt (t : Tables) (rel : Bytes) (a : Nat) : Import :=
  let idx := word rel (a+12) 4
  let v := if verAt t idx = number t 0 then required t 0 else required t 32
  ⟨⟨nameAt t idx,v.version⟩,word rel a 8⟩

abbrev Jump (i : Image) (t : Tables) (rel : Bytes) (a slot : Nat) : Prop :=
  let idx := word rel (a+12) 4
  (idx = 1 ∨ idx = 2) ∧ word rel (a+8) 4 = 7 ∧ word rel (a+16) 8 = 0 ∧
  word rel a 8 = tag i 3 + slot ∧ word rel a 8 % 8 = 0 ∧ writable i (word rel a 8) 8 = true ∧
  word t.symbols (idx*24+4) 4 = 0x12 ∧ word t.symbols (idx*24+8) 16 = 0 ∧
  nameAt t idx ≠ [] ∧ (verAt t idx = number t 0 ∨ verAt t idx = number t 32)

abbrev ClientOK (i : Image) (t : Tables) (rel : Bytes) : Prop :=
  Common i true t ∧ tag i 21 = 0 ∧ tag i 2 = 48 ∧ tag i 20 = 7 ∧
  tag i 0x6fffffff = 2 ∧ NeedRow i t 0 32 ∧ NeedRow i t 32 0 ∧
  number t 0 ≠ number t 32 ∧ verAt t 1 ≠ verAt t 2 ∧
  Jump i t rel 0 24 ∧ Jump i t rel 24 32 ∧ word rel 12 4 ≠ word rel 36 4 ∧
  nameAt t 1 ≠ nameAt t 2 ∧
  (importAt t rel 0).key.name ≠ (importAt t rel 0).key.version ∧
  (importAt t rel 24).key.name ≠ (importAt t rel 24).key.version

def clientData (i : Image) (t : Tables) (rel : Bytes) : Client :=
  ⟨dependencies i t,[required t 0,required t 32],[importAt t rel 0,importAt t rel 24]⟩

instance (i t rel a slot) : Decidable (Jump i t rel a slot) := by unfold Jump; infer_instance
instance (i t a next) : Decidable (NeedRow i t a next) := by unfold NeedRow; infer_instance

def executableData (i : Image) : Option Client := do
  let t ← chunks i true
  let rel ← read i (tag i 23) 48
  if ClientOK i t rel then some (clientData i t rel) else none

def soname (i : Image) (t : Tables) := str t.strings (tag i 14)
def version (t : Tables) (a : Nat) := str t.strings (word t.versions (a+20) 4)

abbrev DefRow (t : Tables) (a flags idx next : Nat) : Prop :=
  word t.versions a 2 = 1 ∧ word t.versions (a+2) 2 = flags ∧
  word t.versions (a+4) 2 = idx ∧ word t.versions (a+6) 2 = 1 ∧
  word t.versions (a+8) 4 = elfHash (version t a) ∧ word t.versions (a+12) 4 = 20 ∧
  word t.versions (a+16) 4 = next ∧ word t.versions (a+24) 4 = 0

def funIdx (t : Tables) := if word t.symbols 28 2 = 0x12 then 1 else 2

def symbol (t : Tables) : Definition :=
  let idx := funIdx t
  ⟨⟨nameAt t idx,version t 28⟩,word t.symbols (idx*24+8) 8,word t.symbols (idx*24+16) 8⟩

abbrev ExportOK (i : Image) (t : Tables) : Prop :=
  let funPos := 24 * funIdx t
  let absIdx := 3 - funIdx t
  let other := 24 * absIdx
  let idx := verAt t (funIdx t)
  Common i false t ∧ tag i 0x6ffffffd = 2 ∧ PlainName (soname i t) ∧
  DefRow t 0 1 1 28 ∧ version t 0 = soname i t ∧ DefRow t 28 0 idx 0 ∧
  version t 28 ≠ [] ∧ 1 < idx ∧ idx < 0x8000 ∧ verAt t absIdx = idx ∧
  word t.symbols (funPos+4) 2 = 0x12 ∧ 0 < word t.symbols (funPos+6) 2 ∧
  word t.symbols (funPos+6) 2 < 0xff00 ∧ word t.symbols (other+4) 4 = 0xfff10011 ∧
  word t.symbols (other+8) 16 = 0 ∧ nameAt t absIdx = version t 28 ∧
  nameAt t (funIdx t) ≠ [] ∧ nameAt t (funIdx t) ≠ version t 28 ∧
  0 < (symbol t).value ∧ 0 < (symbol t).size ∧ executable i (symbol t).value (symbol t).size = true

def libraryData (i : Image) (t : Tables) : Library :=
  ⟨soname i t,dependencies i t,[version t 28],[symbol t]⟩

def sharedData (i : Image) : Option Library := do
  let t ← chunks i false
  if ExportOK i t then some (libraryData i t) else none

def Executable (i : Image) (c : Client) : Prop :=
  ∃ t rel, Slices i true t ∧ read i (tag i 23) 48 = some rel ∧ ClientOK i t rel ∧
    clientData i t rel = c

def Shared (i : Image) (d : Library) : Prop :=
  ∃ t, Slices i false t ∧ ExportOK i t ∧ libraryData i t = d

theorem executable_iff (i : Image) (c : Client) :
    executableData i = some c ↔ Executable i c := by
  simp only [executableData,bind,Option.bind_eq_some,chunks_iff,
    Option.ite_none_right_eq_some,Option.some.injEq,Executable]
  constructor
  · rintro ⟨t,slices,rel,h,ok,eq⟩
    exact ⟨t,rel,slices,h,ok,eq⟩
  · rintro ⟨t,rel,slices,h,ok,eq⟩
    exact ⟨t,slices,rel,h,ok,eq⟩

theorem shared_iff (i : Image) (d : Library) : sharedData i = some d ↔ Shared i d := by
  simp only [sharedData,bind,Option.bind_eq_some,chunks_iff,Option.ite_none_right_eq_some,Option.some.injEq,Shared]

theorem slots_distinct {i : Image} {c : Client} (h : Executable i c) :
    (c.imports.map Import.got).Nodup := by
  obtain ⟨t,rel,_,_,checks,rfl⟩ := h
  obtain ⟨_,_,_,_,_,_,_,_,_,first,second,_⟩ := checks
  have a := first.2.2.2.1
  have b := second.2.2.2.1
  have ne : word rel 0 8 ≠ word rel 24 8 := by omega
  simp [clientData,importAt,ne]

end AbiLean.GnuTables
