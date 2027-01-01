/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasModel

/-!
# A required data library and an optional earlier provider

The client and the two readers do not change. A second leaf DSO can
supply either pointer, both or neither. A version requirement on the
named dependency is checked separately from matching each definition.
The profile only permits plain names, no cross-role exports and one
version per provider. A missing dependency is an observable failure.
-/
namespace AbiLean.OwnerModel
open AliasFiles (Base Host Data)
open AliasModel (Event success)
open DsoLoad (Bytes)
open NeededBinding (Key)
open RelayFiles (File)
open PageModel (Mode)

structure Demand where
  first : Bytes
  second : Bytes
  need : Bytes
  version : Bytes
  left : Bytes
  right : Bytes
  a : Key
  b : Key
  deriving Repr, DecidableEq

structure Offer where
  file : Bytes
  name : Bytes
  slot : Key
  peer : Key
  p : Nat
  q : Nat
  x : Nat
  y : Nat
  deriving Repr, DecidableEq

structure Route where
  a : Bool
  z : Bool
  p : Nat
  q : Nat
  deriving Repr, DecidableEq

structure Report where
  route : Option Route
  event : Event
  deriving Repr, DecidableEq

def requireOf (u : Base) : Demand :=
  ⟨u.first,u.second,u.need,u.a.requirement.version,u.symA.key.name,u.symB.key.name,
   u.a.request.key,u.b.request.key⟩

def facts (f : File) (d : Data) (x y : Nat) : Offer :=
  ⟨f.1,d.lib.name,d.slot.key,d.peer.key,d.p,d.q,x,y⟩

def demand (h : Host) := (AliasFiles.parseBase h).map requireOf

def offer (f : File) : Option Offer := do
  let img ← PageImage.parse f.2
  let d ← AliasTables.ownerData img
  let x ← DataMemory.load (PageImage.byte img) d.p 4
  let y ← DataMemory.load (PageImage.byte img) d.q 4
  return facts f d x y

def offerOpt : Option File → Option (Option Offer)
  | none => some none
  | some f => (offer f).map some

abbrev Names (r : Demand) (d : Offer) :=
  d.slot.name ≠ r.b.name ∧ d.peer.name ≠ r.a.name ∧
  d.slot.name ≠ r.left ∧ d.slot.name ≠ r.right ∧
  d.peer.name ≠ r.left ∧ d.peer.name ≠ r.right

abbrev Required (r : Demand) (d : Offer) :=
  d.file = r.need ∧ d.name = r.need ∧ Names r d

abbrev Earlier (r : Demand) (t : Offer) :=
  t.file = t.name ∧ t.name ≠ r.need ∧ t.name ≠ r.first ∧ t.name ≠ r.second ∧ Names r t

def run (s : Route) (x y : Nat) (m : Mode) : Event :=
  match m.slot,m.data with
  | some why,_ => .first 7 8192 0 why
  | none,none => success x y
  | none,some why =>
    if s.p + 4 ≤ 12288 then
      if s.q + 4 ≤ 12288 then success x y
      else
        let k := 12288 - s.q
        .second x 10 (s.q+k) k why
    else
      let k := 12288 - s.p
      .first 10 (s.p+k) k why

def bound (l v : Offer) (a z : Bool) (m : Mode) : Report :=
  let s : Route := ⟨a,z,l.p,v.q⟩
  ⟨some s,run s l.x v.y m⟩

def resolve (r : Demand) (d t : Offer) (a z : Bool) (m : Mode) : Report :=
  if r.version ≠ d.slot.version then ⟨none,.version⟩
  else if z = false ∧ r.b ≠ d.peer then ⟨none,.missingPeer⟩
  else if a = false ∧ r.a ≠ d.slot then ⟨none,.missingSlot⟩
  else bound (if a then t else d) (if z then t else d) a z m

def resolveTwo (r : Demand) (d t : Offer) (m : Mode) :=
  resolve r d t (decide (t.slot = r.a)) (decide (t.peer = r.b)) m

def evaluate (r : Demand) (d t : Option Offer) (m : Mode) : Option Report :=
  match t with
  | some v =>
    if Earlier r v then
      match d with
      | none => some ⟨none,.dependency⟩
      | some l => if Required r l then some (resolveTwo r l v m) else none
    else none
  | none =>
    match d with
    | none => some ⟨none,.dependency⟩
    | some l => if Required r l then some (resolve r l l false false m) else none

def inspect (h : Host) (c pre : Option File) (m : Mode) : Option Report := do
  evaluate (← demand h) (← offerOpt c) (← offerOpt pre) m

end AbiLean.OwnerModel
