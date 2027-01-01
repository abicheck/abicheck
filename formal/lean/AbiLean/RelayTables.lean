/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.GnuTables

/-!
# GNU ld shared object with one PLT import

The object defines one global function and the absolute symbol of its
version node. Its sole undefined function has a strong version requirement
and an eager JUMP_SLOT. Any permutation of those three symbol rows is
supported. Instruction fetch and relocation are separate checks.
-/
namespace AbiLean.RelayTables
open DsoLoad (Bytes)
open DsoTables (PlainName elfHash)
open GnuImage (Image read writable executable)
open ElfLoad (word)
open GnuTables (Tables tag offsets dependencies nameAt verAt version soname
  DefRow NeedRow number required)
open NeededBinding

structure Relay where
  lib : Library
  requirement : Requirement
  request : Import
  deriving Repr, DecidableEq

structure Rows where
  defs : Tables
  needs : Bytes
  relocation : Bytes
  hash : Bytes
  deriving Repr, DecidableEq

/-- VERDEF and VERNEED use the same string and symbol tables. -/
def Rows.imports (r : Rows) : Tables := { r.defs with versions := r.needs }

def readRows (i : Image) : Option Rows := do
  let s ← read i (tag i 5) (tag i 10)
  let y ← read i (tag i 6) 96
  let z ← read i (tag i 0x6ffffff0) 8
  let d ← read i (tag i 0x6ffffffc) 56
  let v ← read i (tag i 0x6ffffffe) 32
  let j ← read i (tag i 23) 24
  let h ← read i (tag i 4) 36
  return ⟨⟨s,y,z,d⟩,v,j,h⟩

def Slices (i : Image) (r : Rows) : Prop :=
  read i (tag i 5) (tag i 10) = some r.defs.strings ∧
  read i (tag i 6) 96 = some r.defs.symbols ∧
  read i (tag i 0x6ffffff0) 8 = some r.defs.indices ∧
  read i (tag i 0x6ffffffc) 56 = some r.defs.versions ∧
  read i (tag i 0x6ffffffe) 32 = some r.needs ∧
  read i (tag i 23) 24 = some r.relocation ∧
  read i (tag i 4) 36 = some r.hash

theorem readRows_iff (i : Image) (r : Rows) :
    readRows i = some r ↔ Slices i r := by
  rcases r with ⟨⟨s,y,z,d⟩,v,j,h⟩
  simp [readRows,Slices,bind,Option.bind_eq_some,pure,Tables.mk.injEq,Rows.mk.injEq]
  constructor
  · rintro ⟨_,a,_,b,_,c,_,d,_,e,_,f,_,g,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl,rfl⟩
    exact ⟨a,b,c,d,e,f,g⟩
  · rintro ⟨a,b,c,d,e,f,g⟩
    exact ⟨_,a,_,b,_,c,_,d,_,e,_,f,_,g,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl,rfl⟩

/-- Follow the SysV chain at most once per non-null symbol. Cycles,
out-of-range links and a missing terminator all cause rejection. -/
def chain (h : Bytes) : Nat → Nat → Option (List Nat)
  | 0, idx => if idx = 0 then some [] else none
  | n+1, idx =>
    if idx = 0 then some []
    else if idx ≤ 3 then (chain h n (word h (20+4*idx) 4)).map (idx :: ·)
    else none

def bucket (t : Tables) (idx : Nat) := elfHash (nameAt t idx) % 3

def walk (h : Bytes) (k : Nat) := chain h 3 (word h (8+4*k) 4)

/-- ld.bfd prepends each symbol to the bucket for its name. -/
abbrev BucketOK (t : Tables) (h : Bytes) (k : Nat) : Prop :=
  walk h k = some ([3,2,1].filter fun idx => bucket t idx == k)

abbrev HashOK (t : Tables) (h : Bytes) : Prop :=
  word h 0 4 = 3 ∧ word h 4 4 = 4 ∧ word h 20 4 = 0 ∧
  BucketOK t h 0 ∧ BucketOK t h 1 ∧ BucketOK t h 2

theorem hash_reaches {t : Tables} {h : Bytes} (ok : HashOK t h) {idx : Nat}
    (valid : idx ∈ [3,2,1]) : ∃ xs, walk h (bucket t idx) = some xs ∧ idx ∈ xs := by
  have checked : BucketOK t h (bucket t idx) := by
    obtain ⟨_,_,_,a,b,c⟩ := ok
    have bound : bucket t idx < 3 := Nat.mod_lt _ (by decide)
    rcases show bucket t idx = 0 ∨ bucket t idx = 1 ∨ bucket t idx = 2 by omega with e|e|e
    · rw [e]; exact a
    · rw [e]; exact b
    · rw [e]; exact c
  exact ⟨_,checked,List.mem_filter.mpr ⟨valid,by simp⟩⟩

def keys : List Nat :=
  [14,4,5,6,10,11,3,2,20,23,0x6ffffffc,0x6ffffffd,30,0x6ffffffb,0x6ffffffe,0x6fffffff,0x6ffffff0]

abbrev Metadata (i : Image) (r : Rows) : Prop :=
  i.tags.map Prod.fst = List.replicate (offsets i).length 1 ++ keys ∧
  tag i 11 = 24 ∧ tag i 2 = 24 ∧ tag i 20 = 7 ∧
  tag i 30 = 8 ∧ tag i 0x6ffffffb = 1 ∧
  tag i 0x6ffffffd = 2 ∧ tag i 0x6fffffff = 1 ∧
  r.defs.strings.head? = some 0 ∧ r.defs.strings.getLast? = some 0 ∧
  PlainName (soname i r.defs) ∧
  (dependencies i r.defs).all (fun x => decide (PlainName x)) = true ∧
  r.defs.symbols.take 24 = List.replicate 24 0 ∧ verAt r.defs 0 = 0 ∧
  HashOK r.defs r.hash

def Rows.imp (r : Rows) := word r.relocation 12 4

def Rows.node (r : Rows) :=
  if word r.defs.symbols 28 4 = 0xfff10011 then 1
  else if word r.defs.symbols 52 4 = 0xfff10011 then 2 else 3

def Rows.fn (r : Rows) := 6 - r.node - r.imp

def Rows.symbol (r : Rows) : Definition :=
  let pos := 24*r.fn
  ⟨⟨nameAt r.defs r.fn,version r.defs 28⟩,word r.defs.symbols (pos+8) 8,
    word r.defs.symbols (pos+16) 8⟩

def Rows.req (r : Rows) := required r.imports 0

def Rows.request (r : Rows) : Import :=
  ⟨⟨nameAt r.defs r.imp,r.req.version⟩,word r.relocation 0 8⟩

def content (i : Image) (r : Rows) : Relay :=
  ⟨⟨soname i r.defs,dependencies i r.defs,[version r.defs 28],[r.symbol]⟩,
    r.req,r.request⟩

abbrev Roles (r : Rows) : Prop :=
  r.imp ∈ [3,2,1] ∧ r.node ∈ [3,2,1] ∧ r.fn ∈ [3,2,1] ∧
  r.imp ≠ r.node ∧ r.imp ≠ r.fn ∧ r.node ≠ r.fn

abbrev Versions (i : Image) (r : Rows) : Prop :=
  DefRow r.defs 0 1 1 28 ∧ version r.defs 0 = soname i r.defs ∧
  DefRow r.defs 28 0 (verAt r.defs r.fn) 0 ∧ version r.defs 28 ≠ [] ∧
  1 < verAt r.defs r.fn ∧ verAt r.defs r.fn < 0x8000 ∧
  verAt r.defs r.node = verAt r.defs r.fn ∧
  NeedRow i r.imports 0 0 ∧ verAt r.defs r.imp = number r.imports 0 ∧
  verAt r.defs r.imp ≠ verAt r.defs r.fn

abbrev Symbols (r : Rows) : Prop :=
  word r.defs.symbols (24*r.imp+4) 4 = 0x12 ∧ word r.defs.symbols (24*r.imp+8) 16 = 0 ∧
  word r.defs.symbols (24*r.node+4) 4 = 0xfff10011 ∧
  word r.defs.symbols (24*r.node+8) 16 = 0 ∧ nameAt r.defs r.node = version r.defs 28 ∧
  word r.defs.symbols (24*r.fn+4) 2 = 0x12 ∧ 0 < word r.defs.symbols (24*r.fn+6) 2 ∧
  word r.defs.symbols (24*r.fn+6) 2 < 0xff00 ∧
  r.symbol.key.name ≠ [] ∧ r.symbol.key.name ≠ version r.defs 28 ∧
  r.request.key.name ≠ [] ∧ r.request.key.name ≠ r.req.version ∧
  r.request.key.name ≠ version r.defs 28 ∧ r.request.key.name ≠ r.symbol.key.name

abbrev Code (i : Image) (s : Definition) : Prop :=
  0 < s.value ∧ 0 < s.size ∧ s.value + s.size ≤ 4096 ∧ executable i s.value s.size = true

abbrev Got (i : Image) (slot : Nat) : Prop :=
  slot = tag i 3 + 24 ∧ 4096 ≤ slot ∧ slot + 8 ≤ 8192 ∧ slot % 8 = 0 ∧
  writable i (tag i 3) 32 = true ∧ writable i slot 8 = true

abbrev Rules (i : Image) (r : Rows) : Prop :=
  Metadata i r ∧ Roles r ∧ Versions i r ∧ Symbols r ∧ Code i r.symbol ∧
  word r.relocation 8 4 = 7 ∧ word r.relocation 16 8 = 0 ∧ Got i r.request.got

instance (i r) : Decidable (Metadata i r) := by unfold Metadata; infer_instance
instance (i r) : Decidable (Versions i r) := by unfold Versions; infer_instance
instance (r) : Decidable (Symbols r) := by unfold Symbols; infer_instance

def relayData (i : Image) : Option Relay := do
  let r ← readRows i
  if Rules i r then some (content i r) else none

def Forwarder (i : Image) (d : Relay) : Prop :=
  ∃ r, Slices i r ∧ Rules i r ∧ content i r = d

theorem relay_iff (i : Image) (d : Relay) : relayData i = some d ↔ Forwarder i d := by
  simp only [relayData,bind,Option.bind_eq_some,readRows_iff,
    Option.ite_none_right_eq_some,Option.some.injEq,Forwarder]

variable {i : Image} {d : Relay}

theorem Forwarder.single (valid : Forwarder i d) :
    ∃ s, d.lib.symbols = [s] ∧ d.lib.versions = [s.key.version] ∧ Code i s ∧
      s.key.name ≠ d.request.key.name := by
  obtain ⟨r,_,⟨_,_,_,symbols,code,_⟩,rfl⟩ := valid
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,distinct⟩ := symbols
  exact ⟨r.symbol,rfl,rfl,code,Ne.symm distinct⟩

theorem Forwarder.got_bounds (valid : Forwarder i d) :
    4096 ≤ d.request.got ∧ d.request.got + 8 ≤ 8192 ∧ d.request.got % 8 = 0 ∧
    writable i d.request.got 8 = true := by
  obtain ⟨_,_,⟨_,_,_,_,_,_,_,_,lo,hi,aligned,_,rw⟩,rfl⟩ := valid
  exact ⟨lo,hi,aligned,rw⟩

theorem Forwarder.requirement_mem (valid : Forwarder i d) :
    d.requirement.owner ∈ d.lib.needed := by
  obtain ⟨_,_,⟨_,_,versions,_⟩,rfl⟩ := valid
  obtain ⟨_,_,_,_,_,_,_,need,_⟩ := versions
  exact need.2.2.2.2.2.1

theorem Forwarder.version_eq (valid : Forwarder i d) :
    d.request.key.version = d.requirement.version := by
  obtain ⟨_,_,_,rfl⟩ := valid
  rfl

/-- The relocation identifies the import by the high half of r_info. -/
theorem Forwarder.jump_slot (valid : Forwarder i d) :
    ∃ rel idx, read i (tag i 23) 24 = some rel ∧
      idx ∈ [3,2,1] ∧ word rel 12 4 = idx ∧ word rel 8 4 = 7 ∧
      word rel 16 8 = 0 ∧ word rel 0 8 = d.request.got ∧ Got i d.request.got := by
  obtain ⟨r,⟨_,_,_,_,_,rel,_⟩,⟨_,roles,_,_,_,kind,zero,got⟩,rfl⟩ := valid
  exact ⟨r.relocation,r.imp,rel,roles.1,rfl,kind,zero,rfl,got⟩

/-- Both functions are reachable by their SysV hash. VERSYM associates
the definition with VERDEF and the import with VERNEED, even when their
version strings coincide. -/
theorem Forwarder.symbol_rows (valid : Forwarder i d) :
    ∃ r xs ys, Slices i r ∧ content i r = d ∧
      walk r.hash (bucket r.defs r.fn) = some xs ∧ r.fn ∈ xs ∧
      walk r.hash (bucket r.defs r.imp) = some ys ∧ r.imp ∈ ys ∧
      verAt r.defs r.fn = word r.defs.versions 32 2 ∧
      verAt r.defs r.imp = word r.needs 22 2 ∧
      verAt r.defs r.imp ≠ verAt r.defs r.fn := by
  obtain ⟨r,reads,⟨meta,roles,versions,_⟩,eq⟩ := valid
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,hash⟩ := meta
  obtain ⟨_,_,definition,_,_,_,_,_,need,distinct⟩ := versions
  obtain ⟨xs,left,exported⟩ := hash_reaches hash roles.2.2.1
  obtain ⟨ys,right,imported⟩ := hash_reaches hash roles.1
  exact ⟨r,xs,ys,reads,eq,left,exported,right,imported,definition.2.2.1.symm,need,distinct⟩

end AbiLean.RelayTables
