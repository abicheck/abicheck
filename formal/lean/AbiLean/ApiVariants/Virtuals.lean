/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Callable

/-!
# A typed primary table crossing a DSO boundary

Itanium C++ ABI §2.5.2–3. The classes in these probes have no virtual
destructor, secondary table, virtual base or covariant return. Starting
at the address point, each declared virtual occupies one slot. A derived
class keeps the primary table as a prefix. No type adjustment is needed
for this single primary base at offset zero.
-/
namespace AbiLean.ApiVariants
namespace Virtuals

inductive Slot where
  | read | extra | pureExtra | tail
  deriving DecidableEq, Repr

def member (scope : String) (a : Ty) (slot : Slot) : Fn :=
  { scope, object := true, params := [⟨"a", a, none⟩]
    name := match slot with
      | .read => "read"
      | .extra | .pureExtra => "extra"
      | .tail => "tail" }

/-- The 'this' pointer occupies RDI. Even the displaced target receives
the same typed argument, including a possible invisible reference. -/
theorem same_lowering (s t : String) (a : Ty) (i j : Slot) :
    (member s a i).contract = (member t a j).contract := rfl

inductive Edit where
  | append | pureAppend | insert | remove | reorder
  deriving DecidableEq, Repr

def Edit.before : Edit → List Slot
  | .remove | .reorder => [.read, .extra]
  | _ => [.read]

def Edit.after : Edit → List Slot
  | .append => [.read, .extra]
  | .pureAppend => [.read, .pureExtra]
  | .insert | .reorder => [.extra, .read]
  | .remove => [.extra]

def Edit.clientTable (e : Edit) : Bool := e = .append || e = .pureAppend

/-- For appends v_run calls the last slot of its own view of the base.
The client extends its view with Mine::tail. Otherwise the library owns
the object and the client calls read via its declaration index.
A client cannot construct an abstract Mine or name a missing read. -/
def selected (e : Edit) (client library : List Slot) : Option Slot := do
  if e.clientTable then
    guard (!client.contains .pureExtra)
    (client ++ [.tail])[library.length - 1]?
  else
    guard (client.contains .read)
    library[client.findIdx (· = .read)]?

/-- The low bit tests receipt of the sent value. The two upper bits
distinguish a displaced target from the one the client intended. -/
def answer (e : Edit) (received : Nat) : Slot → Nat
  | .read => received
  | .extra => if e.clientTable then received else 2 + received
  | .tail => 4 + received
  | .pureExtra => 0

def run (e : Edit) (client library : List Slot) : Option Nat :=
  (selected e client library).map (answer e 1)

def observe (e : Edit) : Outcome :=
  let first := run e e.before e.before
  let loaded := run e e.before e.after
  let rebuilt := run e e.after e.after
  { old := if first = loaded then .keeps else .breaks
    rebuilt := if rebuilt.isNone then .rejects
      else if first = rebuilt then .accepts else .differs }

/-- The old client always reaches a real entry inside its object's table,
with the right calling convention and a different target. -/
theorem displaced (e : Edit) :
    selected e e.before e.before = some .read ∧
    selected e e.before e.after = some (if e.clientTable then .tail else .extra) ∧
    (observe e).old = .breaks ∧
    (observe e).rebuilt = (if e = .remove ∨ e = .pureAppend then .rejects else .accepts) := by
  cases e <;> decide

/-- [class.virtual] A qualified call suppresses dynamic dispatch. The
signature probe first needs this direct import, then calls the same
method through its unchanged slot. Both calls use the old source operand.
The method has C++ linkage even when the factory has C linkage. -/
def retype (s : String) (a b : Ty) : Outcome :=
  let f := member s a .read
  let g := member s b .read
  { edited true f [g] with others := otherUses a b f [g] }

theorem lost_direct_import (s : String) (a b : Ty) (h : a.param ≠ b.param) :
    (retype s a b).old = .breaks := by
  have ne : (member s b .read).sym ≠ (member s a .read).sym := by
    simp [member, Fn.sym, Ne.symm h]
  simp [retype, edited, exported, AbiLean.ApiBasis.oldClient, AbiLean.ApiBasis.serves,
    AbiLean.ApiBasis.bind, ne, show (member s a .read).home = .library from rfl,
    show (member s b .read).home = .library from rfl]

end Virtuals

def Case.virtuals (c : Case) (a b : Ty) : Option Outcome := do
  if c.edit = "vfunc_signature_changed" then return Virtuals.retype c.context a b
  let e : Virtuals.Edit ← match c.edit with
    | "vfunc_appended" => some .append
    | "pure_vfunc_added" => some .pureAppend
    | "vfunc_inserted" => some .insert
    | "vfunc_removed" => some .remove
    | "vfunc_reordered" => some .reorder
    | _ => none
  guard (a = b)
  return Virtuals.observe e

end AbiLean.ApiVariants
