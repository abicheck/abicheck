/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Record

/-!
# An empty user-provided destructor on VRec

The fields and their meaning never change. Itanium C++ ABI §2.4 and §3.1
leave two possible differences: reuse of a base's tail padding and the way a
value crosses the call. The destructor has no observable body. The rvalue
reference case explicitly defaults the move constructor on both sides.
-/
namespace AbiLean.ApiVariants
namespace RecordTriviality
open AbiLean.Layout (alignUp)

def record (a : Ty) : Rec :=
  { members := [number "a", ⟨"m", "m", a, 0⟩] }

/-- AMD64 psABI §3.2.3. A MEMORY parameter is on the stack, unlike an
invisible reference. A MEMORY result *already* uses caller-provided storage
and returns its address, just like this non-trivial result. -/
def transport (position : String) (p : Pass) : Option Pass :=
  match position, p with
  | "parameter", _ => some p
  | "result", .memory .. => some .reference
  | "result", _ => some p
  | _, _ => none

theorem memory_parameter_changes (s a : Nat) :
    transport "parameter" (.memory s a) ≠ transport "parameter" .reference := by
  simp [transport]

theorem memory_result_keeps (s a : Nat) :
    transport "result" (.memory s a) = transport "result" .reference := rfl

/-- The only field following the base is an int. If its offset stays
fixed then the stride also stays fixed, since alignment did not change. -/
def tail (position : String) (r : Rec) (dtor : Bool) : Nat :=
  if position = "base" then alignUp (if r.pod && !dtor then r.size else r.stop) 4 else 0

def differs (position : String) (r : Rec) : Bool :=
  transport position r.pass != transport position .reference ||
    tail position r false != tail position r true

theorem already_indirect (position : String) (r : Rec)
    (hp : r.pass = .reference) (hn : r.pod = false) :
    differs position r = false := by
  simp [differs, hp, tail, hn]

theorem parameter_iff (r : Rec) :
    differs "parameter" r = true ↔ r.pass ≠ .reference := by
  simp [differs, transport, tail]

/-- On entry to v_take, the new callee checks the low words of RSI and
RDX after its invisible reference in RDI. When the old value used zero
or two general registers, one guard shifts into the other one's slot.
The unused register may hold anything, including a valid object address. -/
theorem shifted_guards (x y word : Nat) (h : x ≠ y) :
    (y, word) ≠ (x, y) ∧ (word, x) ≠ (x, y) := by
  simp [h, Ne.symm h]

/-- VOwner is the scheduled negative control. Its own destructor has
already excluded both register passing and POD base layout. -/
theorem nontrivial_member (position : String) (name : String) (ms : Ty) (u : Bool) :
    differs position (record (.cls name ms false u)) = false := by
  apply already_indirect <;> rfl

end RecordTriviality

/-- The sample client does not require triviality to build. As in Rec.worst,
also account for a client which passes the record by value or derives from it. -/
def Case.recordTriviality (c : Case) (a : Ty) : Outcome :=
  let r := RecordTriviality.record a
  let changed := fun p => RecordTriviality.differs p r
  { old := if changed c.position then .breaks else .keeps
    rebuilt := .accepts
    others := if changed "parameter" || changed "base" then "breaks" else "accepts" }

end AbiLean.ApiVariants
