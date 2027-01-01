/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataTables
import AbiLean.DataImage
import AbiLean.DataCPU

/-!
# One frozen executable and two fixed function providers

The installation variable is the data-only DSO needed by the first
provider. Both mandatory functions and the existing client's code are
checked from bytes. Absence, version and lookup of the data object are
outcomes, distinct from structural rejection by the parser.
-/
namespace AbiLean.DataFiles
open DsoLoad (Bytes)
open GnuImage (Raw Image read parse)
open NeededBinding (Client Library Definition)
open RelayFiles (File Frame Caller ImageBounds)
open DataTables (Owner)
open RelayTables (Relay)

structure Host where
  app : Raw
  left : File
  right : File
  deriving Repr, DecidableEq

structure Base where
  app : Image
  client : Client
  frame : Frame
  left : Image
  a : Relay
  symA : Definition
  right : Image
  b : Library
  symB : Definition
  deriving Repr, DecidableEq

structure Data where
  img : Image
  info : Owner
  slot : Definition
  deriving Repr, DecidableEq

def Base.first (u : Base) := u.a.lib.name
def Base.second (u : Base) := u.b.name
def Base.need (u : Base) := u.a.requirement.owner

/-- The two preexisting calls must already have unique matching providers.
The external object has a different name from either function. -/
def Fixed (h : Host) (u : Base) : Prop :=
  h.left.1 = u.first ∧ h.right.1 = u.second ∧
  u.first ≠ u.second ∧ u.need ≠ u.first ∧ u.need ≠ u.second ∧
  u.client.needed = [u.first,u.second] ∧ u.b.needed = [] ∧
  u.client.requirements =
    [⟨u.second,u.symB.key.version⟩,⟨u.first,u.symA.key.version⟩] ∧
  u.frame.left.key = u.symA.key ∧ u.frame.right.key = u.symB.key ∧
  u.symA.key.name ≠ u.symB.key.name ∧ u.symB.key.name ≠ u.a.request.key.name ∧
  ImageBounds u.app 0x400000 ∧ ImageBounds u.left 0 ∧ ImageBounds u.right 0 ∧
  DataCPU.Left u.left u.symA.value u.symA.size u.a.request.got ∧
  DataCPU.Right u.right u.symB.value u.symB.size

instance (h : Host) (u : Base) : Decidable (Fixed h u) := by
  unfold Fixed
  infer_instance

def parseBase (h : Host) : Option Base := do
  let app ← parse h.app true
  let client ← GnuTables.executableData app
  let f ← RelayFiles.decode ⟨app,client,[]⟩
  let left ← parse h.left.2 false
  let a ← DataTables.readerData left
  let s ← a.lib.symbols.head?
  let right ← parse h.right.2 false
  let b ← GnuTables.sharedData right
  let t ← b.symbols.head?
  let u := Base.mk app client f left a s right b t
  if Fixed h u then some u else none

def Primary (h : Host) (u : Base) : Prop :=
  GnuImage.Profile h.app true u.app ∧ GnuTables.Executable u.app u.client ∧
  (u.client.imports = [u.frame.left,u.frame.right] ∧ Caller u.app u.frame) ∧
  GnuImage.Profile h.left.2 false u.left ∧ DataTables.Reader u.left u.a ∧
  u.a.lib.symbols = [u.symA] ∧
  GnuImage.Profile h.right.2 false u.right ∧ GnuTables.Shared u.right u.b ∧
  u.b.symbols = [u.symB] ∧ Fixed h u

def Identity (u : Base) (f : File) (d : Data) : Prop :=
  f.1 = u.need ∧ d.info.lib.name = u.need ∧
  d.slot.key.name ≠ u.symA.key.name ∧ d.slot.key.name ≠ u.symB.key.name

instance (u : Base) (f : File) (d : Data) : Decidable (Identity u f d) := by
  unfold Identity
  infer_instance

def parseData (u : Base) (f : File) : Option Data := do
  let img ← DataImage.parse f.2
  let info ← DataTables.ownerData img
  let s ← info.lib.symbols.head?
  let d := Data.mk img info s
  if Identity u f d then some d else none

def Supplied (u : Base) (f : File) (d : Data) : Prop :=
  DataImage.Profile f.2 d.img ∧ DataTables.Provider d.img d.info ∧
  d.info.lib.symbols = [d.slot] ∧ Identity u f d

inductive Event where
  | dependency (name : Bytes)
  | version (requester owner version : Bytes)
  | symbol (requester name version : Bytes)
  | returned (x y : Nat)
  deriving Repr, DecidableEq

def Base.missingVersion (u : Base) : Event :=
  .version u.first u.need u.a.requirement.version
def Base.missingSymbol (u : Base) : Event :=
  .symbol u.first u.a.request.key.name u.a.request.key.version

def evaluate (u : Base) (d : Data) : Option Event := do
  if u.a.requirement.version ∉ d.info.lib.versions then return u.missingVersion
  if u.a.request.key ≠ d.slot.key then return u.missingSymbol
  let x ← ElfCall.word (read d.img) d.info.addend
  let y ← ElfCall.word (read u.app) (u.frame.ptr+4)
  return .returned x y

def inspect (h : Host) (candidate : Option File) : Option Event := do
  let u ← parseBase h
  match candidate with
  | none => return .dependency u.need
  | some f => evaluate u (← parseData u f)

end AbiLean.DataFiles
