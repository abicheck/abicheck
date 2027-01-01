/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasTables
import AbiLean.DataFiles
import AbiLean.NeededRecord

/-!
# Two PIC readers of versioned pointers in one data provider

The executable has two fixed PLT calls. Each reader loads a different
pointer slot from the same required DSO. The pointers may select the
same four bytes or partially overlapping windows. Neither a successful
lookup nor any relation between the two windows is required at parse time.
-/
namespace AbiLean.AliasFiles
open GnuImage (Image parse read)
open NeededBinding (Client Definition)
open RelayFiles (File Frame Caller ImageBounds)
open RelayTables (Relay)
open ElfLoad (word)
open GnuTables (tag)

abbrev Host := DataFiles.Host
abbrev Data := AliasTables.Owner

structure Base where
  app : Image
  client : Client
  frame : Frame
  left : Image
  a : Relay
  symA : Definition
  right : Image
  b : Relay
  symB : Definition
  deriving Repr, DecidableEq

def Base.first (u : Base) := u.a.lib.name
def Base.second (u : Base) := u.b.lib.name
def Base.need (u : Base) := u.a.requirement.owner

structure Fixed (h : Host) (u : Base) : Prop where
  hleft : h.left.1 = u.first
  hright : h.right.1 = u.second
  ab : u.first ≠ u.second
  ca : u.need ≠ u.first
  cb : u.need ≠ u.second
  roots : u.client.needed = [u.first,u.second]
  owner : u.b.requirement.owner = u.need
  ver : u.b.requirement.version = u.a.requirement.version
  checks : u.client.requirements =
    [⟨u.second,u.symB.key.version⟩,⟨u.first,u.symA.key.version⟩]
  ka : u.frame.left.key = u.symA.key
  kb : u.frame.right.key = u.symB.key
  diff : u.symA.key.name ≠ u.symB.key.name
  leftOther : u.symA.key.name ≠ u.b.request.key.name
  rightOther : u.symB.key.name ≠ u.a.request.key.name
  distinct : u.a.request.key.name ≠ u.b.request.key.name
  appBounds : ImageBounds u.app 0x400000
  leftBounds : ImageBounds u.left 0
  rightBounds : ImageBounds u.right 0
  first : DataCPU.Left u.left u.symA.value u.symA.size u.a.request.got
  second : DataCPU.Left u.right u.symB.value u.symB.size u.b.request.got

local instance (i : Image) (pc size got : Nat) : Decidable (DataCPU.Left i pc size got) := by
  unfold DataCPU.Left
  infer_instance

instance (h : Host) (u : Base) : Decidable (Fixed h u) := by
  apply decidable_of_iff
    (h.left.1 = u.first ∧ h.right.1 = u.second ∧
     u.first ≠ u.second ∧ u.need ≠ u.first ∧ u.need ≠ u.second ∧
     u.client.needed = [u.first,u.second] ∧ u.b.requirement.owner = u.need ∧
     u.b.requirement.version = u.a.requirement.version ∧
     u.client.requirements = [⟨u.second,u.symB.key.version⟩,⟨u.first,u.symA.key.version⟩] ∧
     u.frame.left.key = u.symA.key ∧ u.frame.right.key = u.symB.key ∧
     u.symA.key.name ≠ u.symB.key.name ∧ u.symA.key.name ≠ u.b.request.key.name ∧
     u.symB.key.name ≠ u.a.request.key.name ∧ u.a.request.key.name ≠ u.b.request.key.name ∧
     ImageBounds u.app 0x400000 ∧ ImageBounds u.left 0 ∧ ImageBounds u.right 0 ∧
     DataCPU.Left u.left u.symA.value u.symA.size u.a.request.got ∧
     DataCPU.Left u.right u.symB.value u.symB.size u.b.request.got)
  constructor <;> rintro ⟨a,b,c,d,e,f,g,i,j,k,l,m,n,o,p,q,r,s,t,v⟩ <;>
    exact ⟨a,b,c,d,e,f,g,i,j,k,l,m,n,o,p,q,r,s,t,v⟩

def Primary (h : Host) (u : Base) : Prop :=
  GnuImage.Profile h.app true u.app ∧ GnuTables.Executable u.app u.client ∧
  (u.client.imports = [u.frame.left,u.frame.right] ∧ Caller u.app u.frame) ∧
  GnuImage.Profile h.left.2 false u.left ∧ DataTables.Reader u.left u.a ∧
  u.a.lib.symbols = [u.symA] ∧
  GnuImage.Profile h.right.2 false u.right ∧ DataTables.Reader u.right u.b ∧
  u.b.lib.symbols = [u.symB] ∧ Fixed h u

def parseBase (h : Host) : Option Base := do
  let app ← parse h.app true
  let client ← GnuTables.executableData app
  let frame ← RelayFiles.decode ⟨app,client,[]⟩
  let left ← parse h.left.2 false
  let a ← DataTables.readerData left
  let [s] := a.lib.symbols | none
  let right ← parse h.right.2 false
  let b ← DataTables.readerData right
  let [t] := b.lib.symbols | none
  let u := Base.mk app client frame left a s right b t
  if Fixed h u then some u else none

/-- Cross-matches between reader names are outside this profile.
A missing export or version remains a binding outcome. -/
abbrev Identity (u : Base) (f : File) (d : Data) : Prop :=
  f.1 = u.need ∧ d.lib.name = u.need ∧
  d.slot.key.name ≠ u.b.request.key.name ∧ d.peer.key.name ≠ u.a.request.key.name ∧
  d.slot.key.name ≠ u.symA.key.name ∧ d.slot.key.name ≠ u.symB.key.name ∧
  d.peer.key.name ≠ u.symA.key.name ∧ d.peer.key.name ≠ u.symB.key.name

def Supplied (u : Base) (f : File) (d : Data) : Prop :=
  PageImage.Profile f.2 d.img ∧ AliasTables.Provider d ∧ Identity u f d

def parseData (u : Base) (f : File) : Option Data := do
  let img ← PageImage.parse f.2
  let d ← AliasTables.ownerData img
  if Identity u f d then some d else none

variable {h : Host} {u v : Base} {d t : Data} {f : File}

theorem Primary.fixed (base : Primary h u) : Fixed h u :=
  base.2.2.2.2.2.2.2.2.2

theorem Supplied.name (file : Supplied u f d) : d.lib.name = u.need :=
  file.2.2.2.1

theorem Supplied.cross (file : Supplied u f d) :
    d.slot.key.name ≠ u.b.request.key.name ∧ d.peer.key.name ≠ u.a.request.key.name :=
  ⟨file.2.2.2.2.1,file.2.2.2.2.2.1⟩

theorem Supplied.leaf (file : Supplied u f d) : d.lib.needed = [] :=
  file.2.1.exports.2.2.2.2

theorem Supplied.symbols (file : Supplied u f d) : d.lib.symbols = [d.slot,d.peer] :=
  file.2.1.exports.2.1

theorem Supplied.distinct (file : Supplied u f d) : d.slot.key.name ≠ d.peer.key.name :=
  file.2.1.exports.1

theorem Supplied.relative (file : Supplied u f d) :
    ∃ rel, read d.img (tag d.img 7) 48 = some rel ∧
      word rel 0 8 = 8192 ∧ word rel 8 8 = 8 ∧ word rel 16 8 = d.p ∧
      word rel 24 8 = 8200 ∧ word rel 32 8 = 8 ∧ word rel 40 8 = d.q :=
  file.2.1.relative

theorem Supplied.slots (file : Supplied u f d) :
    d.slot.value = 8192 ∧ d.peer.value = 8200 :=
  ⟨file.2.1.slots.1,file.2.1.slots.2.1⟩

theorem Supplied.bounds (file : Supplied u f d) :
    8208 ≤ d.p ∧ d.p+4 ≤ 16384 ∧ 8208 ≤ d.q ∧ d.q+4 ≤ 16384 := by
  obtain ⟨⟨a,b,_⟩,c,e,_⟩ := file.2.1.cells
  exact ⟨a,b,c,e⟩

theorem Supplied.left (file : Supplied u f d) :
    ∀ i < 4, PageImage.byte d.img (d.p+i) ≠ none :=
  file.1.mapped file.2.1.cells.1.2.2

theorem Supplied.right (file : Supplied u f d) :
    ∀ i < 4, PageImage.byte d.img (d.q+i) ≠ none :=
  file.1.mapped file.2.1.cells.2.2.2

theorem parseData_iff : parseData u f = some d ↔ Supplied u f d := by
  constructor
  · intro ok
    obtain ⟨i,readImg,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨t,readObj,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨ident,eq⟩ := Option.ite_none_right_eq_some.mp ok
    cases eq
    obtain ⟨rfl,provider⟩ := (AliasTables.owner_iff _ _).mp readObj
    exact ⟨(PageImage.parse_iff _ _).mp readImg,provider,ident⟩
  · rintro ⟨img,owner,ident⟩
    have provider := (AliasTables.owner_iff d.img d).mpr ⟨rfl,owner⟩
    simp only [parseData,bind,(PageImage.parse_iff _ _).mpr img,provider,Option.some_bind]
    exact if_pos ident

theorem parseBase_iff : parseBase h = some u ↔ Primary h u := by
  constructor
  · intro ok
    obtain ⟨app,h₁,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨client,h₂,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨frame,h₃,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨left,h₄,ok⟩ := Option.bind_eq_some.mp ok
    obtain ⟨a,h₅,ok⟩ := Option.bind_eq_some.mp ok
    split at ok
    · rename_i s sa
      obtain ⟨right,h₆,ok⟩ := Option.bind_eq_some.mp ok
      obtain ⟨b,h₇,ok⟩ := Option.bind_eq_some.mp ok
      split at ok
      · rename_i t sb
        obtain ⟨fixed,eq⟩ := Option.ite_none_right_eq_some.mp ok
        cases eq
        exact ⟨(GnuImage.parse_iff _ _ _).mp h₁,(GnuTables.executable_iff _ _).mp h₂,
          RelayFiles.decode_iff.mp h₃,(GnuImage.parse_iff _ _ _).mp h₄,
          (DataTables.reader_iff _ _).mp h₅,sa,(GnuImage.parse_iff _ _ _).mp h₆,
          (DataTables.reader_iff _ _).mp h₇,sb,fixed⟩
      · contradiction
    · contradiction
  · rintro ⟨app,client,frame,left,a,s,right,b,t,fixed⟩
    have code := (RelayFiles.decode_iff (i := ⟨u.app,u.client,[]⟩) (f := u.frame)).mpr frame
    simp only [parseBase,bind,(GnuImage.parse_iff _ _ _).mpr app,
      (GnuTables.executable_iff _ _).mpr client,code,(GnuImage.parse_iff _ _ _).mpr left,
      (DataTables.reader_iff _ _).mpr a,s,(GnuImage.parse_iff _ _ _).mpr right,
      (DataTables.reader_iff _ _).mpr b,t,Option.some_bind]
    exact if_pos fixed

theorem Primary.unique (a : Primary h u) (b : Primary h v) : u = v :=
  Option.some.inj ((parseBase_iff.mpr a).symm.trans (parseBase_iff.mpr b))

theorem Supplied.unique (a : Supplied u f d) (b : Supplied u f t) : d = t :=
  Option.some.inj ((parseData_iff.mpr a).symm.trans (parseData_iff.mpr b))

end AbiLean.AliasFiles
