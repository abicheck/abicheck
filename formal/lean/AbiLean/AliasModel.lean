/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasEvents
import AbiLean.AliasFiles

/-!
# Reading two possibly aliased objects in a single installation

The checker reads both operands from one mapped image. The two eager
lookups are processed in the opposite order to the calls. No reads
are performed after the first denial.
-/
namespace AbiLean.AliasModel
open AliasFiles
open PageModel (Mode policy)
open PageRead (Allowed First)
open PageImage (byte)
open DataMemory (load)
open RelayFiles (File)

def reads (d : Data) (m : Mode) : Option Event := do
  if let some why := m.slot then return .first 7 8192 0 why
  let get := fun p => PageRead.read (byte d.img) (policy m 0) p 4
  match ← get d.p with
  | .fault k r => return .first 10 (d.p+k) k r
  | .value x =>
    match ← get d.q with
    | .fault k r => return .second x 10 (d.q+k) k r
    | .value y => return success x y

def evaluate (u : Base) (d : Data) (m : Mode) : Option Event :=
  if u.a.requirement.version ∉ d.lib.versions then some .version
  else if u.b.request.key ≠ d.peer.key then some .missingPeer
  else if u.a.request.key ≠ d.slot.key then some .missingSlot
  else reads d m

def inspect (h : Host) (c : Option File) (m : Mode) : Option Event := do
  let u ← parseBase h
  match c with
  | none => return .dependency
  | some f => evaluate u (← parseData u f) m

def Domain (h : Host) (c : Option File) : Prop :=
  ∃ u, Primary h u ∧ (∀ f, c = some f → ∃ d, Supplied u f d)

inductive Access (d : Data) (m : Mode) : Event → Prop
  | slot {why} (closed : m.slot = some why) : Access d m (.first 7 8192 0 why)
  | first {k why} (opened : m.slot = none) (fail : First (policy m 0) d.p 4 k why) :
      Access d m (.first 10 (d.p+k) k why)
  | second {x k why} (opened : m.slot = none) (allow : Allowed (policy m 0) d.p 4)
      (left : load (byte d.img) d.p 4 = some x) (fail : First (policy m 0) d.q 4 k why) :
      Access d m (.second x 10 (d.q+k) k why)
  | returned {x y} (opened : m.slot = none) (allow : Allowed (policy m 0) d.p 4)
      (left : load (byte d.img) d.p 4 = some x) (permit : Allowed (policy m 0) d.q 4)
      (right : load (byte d.img) d.q 4 = some y) : Access d m (success x y)

end AbiLean.AliasModel
