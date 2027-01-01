/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasTables

/-!
# Re-reading the versioned tables through a different byte source

The image supplies the already decoded dynamic tags and segment bounds.
Each list below names all byte reads in the corresponding table grammar,
including the SysV hash and the complete relocation array. Addresses are
link-time virtual addresses. The intervals may overlap or coincide.
-/
namespace AbiLean.LiveSlices
open DsoLoad (Bytes)
open GnuImage (Image read)
open GnuTables (tag)

structure Window where
  start : Nat
  size : Nat
  deriving Repr, DecidableEq

abbrev Read := Nat → Nat → Option Bytes

def Agree (i : Image) (get : Read) (ws : List Window) :=
  ∀ w ∈ ws, get w.start w.size = read i w.start w.size

def Available (i : Image) (ws : List Window) :=
  ∀ w ∈ ws, ∃ bs, read i w.start w.size = some bs

def client (i : Image) : List Window :=
  [⟨tag i 5,tag i 10⟩,⟨tag i 6,72⟩,⟨tag i 0x6ffffff0,6⟩,
   ⟨tag i 0x6ffffffe,64⟩,⟨tag i 23,48⟩,⟨tag i 4,24⟩]

def reader (i : Image) : List Window :=
  [⟨tag i 5,tag i 10⟩,⟨tag i 6,96⟩,⟨tag i 0x6ffffff0,8⟩,
   ⟨tag i 0x6ffffffc,56⟩,⟨tag i 0x6ffffffe,32⟩,⟨tag i 7,24⟩,⟨tag i 4,36⟩]

def owner (i : Image) : List Window :=
  [⟨tag i 5,tag i 10⟩,⟨tag i 6,96⟩,⟨tag i 0x6ffffff0,8⟩,
   ⟨tag i 0x6ffffffc,56⟩,⟨tag i 7,48⟩,⟨tag i 4,36⟩]

/-- The client's version bytes hold two requirements. We reuse the
six-field container and make the hash check's byte input explicit. -/
def clientRows (i : Image) (get : Read) : Option AliasTables.Rows := do
  let s ← get (tag i 5) (tag i 10)
  let y ← get (tag i 6) 72
  let z ← get (tag i 0x6ffffff0) 6
  let v ← get (tag i 0x6ffffffe) 64
  let r ← get (tag i 23) 48
  let h ← get (tag i 4) 24
  return ⟨⟨s,y,z,v⟩,r,h⟩

def readerRows (i : Image) (get : Read) : Option RelayTables.Rows := do
  let s ← get (tag i 5) (tag i 10)
  let y ← get (tag i 6) 96
  let z ← get (tag i 0x6ffffff0) 8
  let d ← get (tag i 0x6ffffffc) 56
  let v ← get (tag i 0x6ffffffe) 32
  let j ← get (tag i 7) 24
  let h ← get (tag i 4) 36
  return ⟨⟨s,y,z,d⟩,v,j,h⟩

def ownerRows (i : Image) (get : Read) : Option AliasTables.Rows := do
  let s ← get (tag i 5) (tag i 10)
  let y ← get (tag i 6) 96
  let z ← get (tag i 0x6ffffff0) 8
  let v ← get (tag i 0x6ffffffc) 56
  let r ← get (tag i 7) 48
  let h ← get (tag i 4) 36
  return ⟨⟨s,y,z,v⟩,r,h⟩

variable {i : Image} {get : Read} {c : NeededBinding.Client}
  {r : RelayTables.Relay} {d : AliasTables.Owner}

theorem client_ok (ok : GnuTables.Executable i c) : Available i (client i) := by
  obtain ⟨t,rel,⟨a,b,k,v⟩,e,⟨⟨_,_,_,_,h,_⟩,_⟩,_⟩ := ok
  simp only [if_true] at v
  simp [Available,client,List.forall_mem_cons,a,b,k,v,e,h]

theorem reader_ok (ok : DataTables.Reader i r) : Available i (reader i) := by
  obtain ⟨_,⟨a,b,k,v,n,e,h⟩,_⟩ := ok
  simp [Available,reader,List.forall_mem_cons,a,b,k,v,n,e,h]

theorem owner_ok (ok : AliasTables.Provider d) : Available d.img (owner d.img) := by
  obtain ⟨_,⟨a,b,k,v,e,h⟩,_⟩ := ok
  simp [Available,owner,List.forall_mem_cons,a,b,k,v,e,h]

theorem client_rows (a : Agree i get (client i)) :
    clientRows i get = clientRows i (read i) := by
  simp [Agree,client,List.forall_mem_cons] at a
  obtain ⟨s,y,z,v,r,h⟩ := a
  simp only [clientRows,s,y,z,v,r,h]

theorem reader_rows (a : Agree i get (reader i)) :
    readerRows i get = DataTables.rows i := by
  simp [Agree,reader,List.forall_mem_cons] at a
  obtain ⟨s,y,z,d,v,r,h⟩ := a
  simp only [readerRows,DataTables.rows,s,y,z,d,v,r,h]

theorem owner_rows (a : Agree i get (owner i)) :
    ownerRows i get = AliasTables.rows i := by
  simp [Agree,owner,List.forall_mem_cons] at a
  obtain ⟨s,y,z,v,r,h⟩ := a
  simp only [ownerRows,AliasTables.rows,s,y,z,v,r,h]

open GnuTables (keys offsets dependencies NeedRow number verAt Jump nameAt importAt)
open ElfLoad (word)
open DsoTables (PlainName)

/-- In GnuTables.Common the hash table is read inside the predicate.
Here the same condition consumes bytes from the supplied reader. -/
abbrev ClientRules (i : Image) (t : GnuTables.Tables) (rel hash : Bytes) : Prop :=
  (i.tags.map Prod.fst = List.replicate (offsets i).length 1 ++ keys true ∧
   tag i 11 = 24 ∧ tag i 30 = 8 ∧ tag i 0x6ffffffb = 1 ∧
   hash = [1,0,0,0,3,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,1,0,0,0] ∧
   t.strings.head? = some 0 ∧ t.strings.getLast? = some 0 ∧
   (dependencies i t).all (fun x => decide (PlainName x)) = true ∧
   t.symbols.take 24 = List.replicate 24 0 ∧ word t.indices 0 2 = 0) ∧
  tag i 21 = 0 ∧ tag i 2 = 48 ∧ tag i 20 = 7 ∧
  tag i 0x6fffffff = 2 ∧ NeedRow i t 0 32 ∧ NeedRow i t 32 0 ∧
  number t 0 ≠ number t 32 ∧ verAt t 1 ≠ verAt t 2 ∧
  Jump i t rel 0 24 ∧ Jump i t rel 24 32 ∧ word rel 12 4 ≠ word rel 36 4 ∧
  nameAt t 1 ≠ nameAt t 2 ∧
  (importAt t rel 0).key.name ≠ (importAt t rel 0).key.version ∧
  (importAt t rel 24).key.name ≠ (importAt t rel 24).key.version

def clientData (i : Image) (get : Read) : Option NeededBinding.Client := do
  let t ← clientRows i get
  if ClientRules i t.defs t.rela t.hash then some (GnuTables.clientData i t.defs t.rela)
  else none

def readerData (i : Image) (get : Read) : Option RelayTables.Relay := do
  let t ← readerRows i get
  if DataTables.ReaderRules i t then some (RelayTables.content i t) else none

def ownerData (i : Image) (get : Read) : Option AliasTables.Owner := do
  let t ← ownerRows i get
  if AliasTables.Rules i t then some (AliasTables.content i t) else none

private theorem rules {t : GnuTables.Tables} {rel hash : Bytes}
    (hit : read i (tag i 4) 24 = some hash) :
    ClientRules i t rel hash ↔ GnuTables.ClientOK i t rel := by
  simp only [ClientRules,GnuTables.ClientOK,GnuTables.Common,hit,Option.some.injEq]

private theorem client_slices (i : Image) (t : AliasTables.Rows) :
    clientRows i (read i) = some t ↔
      GnuTables.Slices i true t.defs ∧ read i (tag i 23) 48 = some t.rela ∧
      read i (tag i 4) 24 = some t.hash := by
  rcases t with ⟨⟨s,y,z,v⟩,rel,hash⟩
  simp [clientRows,GnuTables.Slices,bind,Option.bind_eq_some,pure]
  constructor
  · rintro ⟨_,a,_,b,_,k,_,v,_,e,_,h,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl⟩
    exact ⟨⟨a,b,k,v⟩,e,h⟩
  · rintro ⟨⟨a,b,k,v⟩,e,h⟩
    exact ⟨_,a,_,b,_,k,_,v,_,e,_,h,⟨rfl,rfl,rfl,rfl⟩,rfl,rfl⟩

/-- The complete decoders also agree on rejection, without assuming
that any slice was initially available. -/
theorem client_eq (a : Agree i get (client i)) :
    clientData i get = GnuTables.executableData i := by
  apply Option.eq_of_eq_some
  intro c
  rw [GnuTables.executable_iff,clientData,client_rows a]
  simp only [bind,Option.bind_eq_some,client_slices,Option.ite_none_right_eq_some,
    Option.some.injEq]
  constructor
  · rintro ⟨t,⟨sl,rel,h⟩,ok,eq⟩
    exact ⟨t.defs,t.rela,sl,rel,(rules h).mp ok,eq⟩
  · rintro ⟨t,rel,sl,e,ok,eq⟩
    have hash := ok.1.2.2.2.2.1
    exact ⟨⟨t,rel,_⟩,⟨sl,e,hash⟩,(rules hash).mpr ok,eq⟩

theorem reader_eq (a : Agree i get (reader i)) :
    readerData i get = DataTables.readerData i := by
  rw [readerData,reader_rows a]
  rfl

theorem owner_eq (a : Agree i get (owner i)) :
    ownerData i get = AliasTables.ownerData i := by
  rw [ownerData,owner_rows a]
  rfl

theorem client_again (ok : GnuTables.Executable i c) (a : Agree i get (client i)) :
    clientData i get = some c := (client_eq a).trans ((GnuTables.executable_iff _ _).mpr ok)

theorem reader_again (ok : DataTables.Reader i r) (a : Agree i get (reader i)) :
    readerData i get = some r := (reader_eq a).trans ((DataTables.reader_iff _ _).mpr ok)

theorem owner_again (ok : AliasTables.Provider d) (a : Agree d.img get (owner d.img)) :
    ownerData d.img get = some d :=
  (owner_eq a).trans ((AliasTables.owner_iff _ _).mpr ⟨rfl,ok⟩)


/-! Exactness concerns equality of complete table bytes. A decoded
symbol or request may stay the same after some of its input bytes change. -/

theorem client_exact (ok : GnuTables.Executable i c) :
    clientRows i get = clientRows i (read i) ↔ Agree i get (client i) := by
  refine ⟨fun hit => ?_,client_rows⟩
  obtain ⟨t,rel,sl,e,valid,_⟩ := ok
  have h := valid.1.2.2.2.2.1
  rw [(client_slices i ⟨t,rel,_⟩).mpr ⟨sl,e,h⟩] at hit
  simp only [clientRows,bind,Option.bind_eq_some,pure,Option.some.injEq] at hit
  obtain ⟨_,a,_,b,_,k,_,v,_,z,_,w,eq⟩ := hit
  obtain ⟨s,y,j,r⟩ := sl
  simp only [if_true] at r
  cases eq
  simp [Agree,client,List.forall_mem_cons,a,b,k,v,z,w,s,y,j,r,e,h]

theorem reader_exact (ok : DataTables.Reader i r) :
    readerRows i get = DataTables.rows i ↔ Agree i get (reader i) := by
  refine ⟨fun hit => ?_,reader_rows⟩
  obtain ⟨t,sl,_⟩ := ok
  rw [(DataTables.rows_iff i t).mpr sl] at hit
  simp only [readerRows,bind,Option.bind_eq_some,pure,Option.some.injEq] at hit
  obtain ⟨_,a,_,b,_,k,_,v,_,n,_,z,_,w,eq⟩ := hit
  cases eq
  obtain ⟨s,y,j,d,m,e,h⟩ := sl
  simp [Agree,reader,List.forall_mem_cons,a,b,k,v,n,z,w,s,y,j,d,m,e,h]

theorem owner_exact (ok : AliasTables.Provider d) :
    ownerRows d.img get = AliasTables.rows d.img ↔ Agree d.img get (owner d.img) := by
  refine ⟨fun hit => ?_,owner_rows⟩
  obtain ⟨t,sl,_⟩ := ok
  rw [(AliasTables.rows_iff d.img t).mpr sl] at hit
  simp only [ownerRows,bind,Option.bind_eq_some,pure,Option.some.injEq] at hit
  obtain ⟨_,a,_,b,_,k,_,v,_,z,_,w,eq⟩ := hit
  cases eq
  obtain ⟨s,y,j,r,e,h⟩ := sl
  simp [Agree,owner,List.forall_mem_cons,a,b,k,v,z,w,s,y,j,r,e,h]

end AbiLean.LiveSlices
