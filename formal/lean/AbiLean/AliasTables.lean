/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageImage
import AbiLean.DataTables

/-!
# A GNU ld provider with two pointer exports

The dynamic symbol order is independent of the two RELATIVE records.
The records target the slots at 8192 and 8200 in this order. Classify
the symbols by those addresses, check both versioned hash paths, and
expose them in slot order. The selected words can overlap arbitrarily.
-/
namespace AbiLean.AliasTables
open DsoLoad (Bytes)
open ElfLoad (word)
open GnuImage (Image read writable)
open GnuTables (Tables tag dependencies nameAt verAt version soname DefRow)
open NeededBinding (Library Definition)
open RelayTables (HashOK bucket walk)

structure Owner where
  img : Image
  lib : Library
  slot : Definition
  peer : Definition
  p : Nat
  q : Nat
  deriving Repr, DecidableEq

structure Rows where
  defs : Tables
  rela : Bytes
  hash : Bytes
  deriving Repr, DecidableEq

def rows (i : Image) : Option Rows := do
  let s ← read i (tag i 5) (tag i 10)
  let y ← read i (tag i 6) 96
  let z ← read i (tag i 0x6ffffff0) 8
  let v ← read i (tag i 0x6ffffffc) 56
  let r ← read i (tag i 7) 48
  let h ← read i (tag i 4) 36
  return ⟨⟨s,y,z,v⟩,r,h⟩

def Slices (i : Image) (r : Rows) : Prop :=
  read i (tag i 5) (tag i 10) = some r.defs.strings ∧
  read i (tag i 6) 96 = some r.defs.symbols ∧
  read i (tag i 0x6ffffff0) 8 = some r.defs.indices ∧
  read i (tag i 0x6ffffffc) 56 = some r.defs.versions ∧
  read i (tag i 7) 48 = some r.rela ∧
  read i (tag i 4) 36 = some r.hash

theorem rows_iff (i : Image) (r : Rows) : rows i = some r ↔ Slices i r := by
  rcases r with ⟨⟨s,y,z,v⟩,rel,hash⟩
  simp [rows,Slices,bind,Option.bind_eq_some,pure,Tables.mk.injEq,Rows.mk.injEq]
  constructor
  · rintro ⟨_,a,_,b,_,c,_,d,_,e,_,f,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl⟩
    exact ⟨a,b,c,d,e,f⟩
  · rintro ⟨a,b,c,d,e,f⟩
    exact ⟨_,a,_,b,_,c,_,d,_,e,_,f,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl⟩

def index (t : Tables) (addr : Nat) :=
  if word t.symbols 32 8 = addr then 1 else if word t.symbols 56 8 = addr then 2 else 3

def symbol (t : Tables) (idx : Nat) : Definition :=
  ⟨⟨nameAt t idx,version t 28⟩,word t.symbols (24*idx+8) 8,word t.symbols (24*idx+16) 8⟩

def Rows.a (r : Rows) := index r.defs 8192
def Rows.b (r : Rows) := index r.defs 8200
def Rows.node (r : Rows) := 6 - r.a - r.b

def content (i : Image) (r : Rows) : Owner :=
  let slot := symbol r.defs r.a
  let peer := symbol r.defs r.b
  ⟨i,⟨soname i r.defs,dependencies i r.defs,[version r.defs 28],[slot,peer]⟩,
    slot,peer,word r.rela 16 8,word r.rela 40 8⟩

abbrev Metadata (i : Image) (t : Tables) : Prop :=
  i.tags.map Prod.fst = DataTables.ownerKeys ∧
  tag i 11 = 24 ∧ tag i 8 = 48 ∧ tag i 9 = 24 ∧ tag i 0x6ffffff9 = 2 ∧
  tag i 30 = 8 ∧ tag i 0x6ffffffb = 1 ∧ tag i 0x6ffffffd = 2 ∧
  t.strings.head? = some 0 ∧ t.strings.getLast? = some 0 ∧
  DsoTables.PlainName (soname i t) ∧ t.symbols.take 24 = List.replicate 24 0 ∧ verAt t 0 = 0

abbrev Versions (i : Image) (r : Rows) : Prop :=
  let t := r.defs
  let v := verAt t r.a
  DefRow t 0 1 1 28 ∧ version t 0 = soname i t ∧ DefRow t 28 0 v 0 ∧
  version t 28 ≠ [] ∧ 1 < v ∧ v < 0x8000 ∧ verAt t r.b = v ∧ verAt t r.node = v ∧
  r.node ∈ [3,2,1] ∧ r.node ≠ r.a ∧ r.node ≠ r.b ∧
  word t.symbols (24*r.node+4) 4 = 0xfff10011 ∧ word t.symbols (24*r.node+8) 16 = 0 ∧
  nameAt t r.node = version t 28

abbrev Object (i : Image) (t : Tables) (idx addr : Nat) : Prop :=
  idx ∈ [3,2,1] ∧ nameAt t idx ≠ [] ∧ nameAt t idx ≠ version t 28 ∧
  word t.symbols (24*idx+4) 2 = 0x11 ∧ 0 < word t.symbols (24*idx+6) 2 ∧
  word t.symbols (24*idx+6) 2 < 0xff00 ∧ (symbol t idx).size = 8 ∧
  (symbol t idx).value = addr ∧ writable i addr 8 = true

abbrev Cell (i : Image) (p : Nat) : Prop :=
  8208 ≤ p ∧ p+4 ≤ 16384 ∧ PageImage.Writable i p 4

abbrev Rules (i : Image) (r : Rows) : Prop :=
  Metadata i r.defs ∧ dependencies i r.defs = [] ∧ HashOK r.defs r.hash ∧
  Versions i r ∧ Object i r.defs r.a 8192 ∧ Object i r.defs r.b 8200 ∧
  nameAt r.defs r.a ≠ nameAt r.defs r.b ∧
  word r.rela 0 8 = 8192 ∧ word r.rela 8 8 = 8 ∧ Cell i (word r.rela 16 8) ∧
  word r.rela 24 8 = 8200 ∧ word r.rela 32 8 = 8 ∧ Cell i (word r.rela 40 8)

instance (i t) : Decidable (Metadata i t) := by unfold Metadata; infer_instance
instance (i r) : Decidable (Versions i r) := by unfold Versions; infer_instance
instance (i t n p) : Decidable (Object i t n p) := by unfold Object; infer_instance

def ownerData (i : Image) : Option Owner := do
  let r ← rows i
  if Rules i r then some (content i r) else none

def Provider (d : Owner) : Prop :=
  ∃ r, Slices d.img r ∧ Rules d.img r ∧ content d.img r = d

theorem owner_iff (i : Image) (d : Owner) :
    ownerData i = some d ↔ d.img = i ∧ Provider d := by
  constructor
  · intro ok
    obtain ⟨r,hit,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨valid,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases eq
    exact ⟨rfl,r,(rows_iff i r).mp hit,valid,rfl⟩
  · rintro ⟨rfl,r,slices,valid,eq⟩
    simp only [ownerData,bind,(rows_iff _ _).mpr slices,Option.some_bind,if_pos valid,eq]

variable {d : Owner}

theorem Provider.extract (ok : Provider d) :
    ∃ i r, Slices i r ∧ Rules i r ∧ content i r = d :=
  ⟨d.img,ok⟩

theorem Provider.cells (ok : Provider d) : Cell d.img d.p ∧ Cell d.img d.q := by
  obtain ⟨_,_,_,⟨_,_,_,_,_,_,_,_,_,a,_,_,b⟩,rfl⟩ := ok.extract
  exact ⟨a,b⟩

theorem Provider.slots (ok : Provider d) :
    d.slot.value = 8192 ∧ d.peer.value = 8200 ∧ d.slot.size = 8 ∧ d.peer.size = 8 ∧
      writable d.img 8192 8 = true ∧ writable d.img 8200 8 = true := by
  obtain ⟨_,_,_,⟨_,_,_,_,⟨_,_,_,_,_,_,a,sa,wa⟩,⟨_,_,_,_,_,_,b,sb,wb⟩,_⟩,rfl⟩ := ok.extract
  exact ⟨sa,sb,a,b,wa,wb⟩

theorem Provider.relative (ok : Provider d) :
    ∃ rel, read d.img (tag d.img 7) 48 = some rel ∧
      word rel 0 8 = 8192 ∧ word rel 8 8 = 8 ∧ word rel 16 8 = d.p ∧
      word rel 24 8 = 8200 ∧ word rel 32 8 = 8 ∧ word rel 40 8 = d.q := by
  obtain ⟨_,r,⟨_,_,_,_,hit,_⟩,⟨_,_,_,_,_,_,_,a,b,_,c,e,_⟩,rfl⟩ := ok.extract
  exact ⟨r.rela,hit,a,b,rfl,c,e,rfl⟩

/-- Distinct export names make address ordering independent of hash-chain
order. Each non-null object row is reachable in its own SysV bucket. -/
theorem Provider.exports (ok : Provider d) :
    d.slot.key.name ≠ d.peer.key.name ∧ d.lib.symbols = [d.slot,d.peer] ∧
      d.lib.versions = [d.slot.key.version] ∧ d.slot.key.version = d.peer.key.version ∧
      d.lib.needed = [] := by
  obtain ⟨_,_,_,⟨_,deps,_,_,_,_,ne,_⟩,rfl⟩ := ok.extract
  exact ⟨ne,rfl,rfl,rfl,deps⟩

theorem Provider.reachable (ok : Provider d) :
    ∃ r xs ys, Slices d.img r ∧ d.slot = symbol r.defs r.a ∧ d.peer = symbol r.defs r.b ∧
      walk r.hash (bucket r.defs r.a) = some xs ∧ r.a ∈ xs ∧
      walk r.hash (bucket r.defs r.b) = some ys ∧ r.b ∈ ys ∧
      verAt r.defs r.a = word r.defs.versions 32 2 ∧ verAt r.defs r.b = verAt r.defs r.a := by
  obtain ⟨_,r,slices,⟨_,_,hash,versions,a,b,_⟩,rfl⟩ := ok.extract
  obtain ⟨_,_,definition,_,_,_,both,_⟩ := versions
  obtain ⟨xs,walkA,hitA⟩ := RelayTables.hash_reaches hash a.1
  obtain ⟨ys,walkB,hitB⟩ := RelayTables.hash_reaches hash b.1
  exact ⟨r,xs,ys,slices,rfl,rfl,walkA,hitA,walkB,hitB,definition.2.2.1.symm,both⟩

end AbiLean.AliasTables
