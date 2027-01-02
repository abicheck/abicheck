/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Types

/-!
# Public bases after a payload

Itanium C++ ABI §2.4. None of the bases is dynamic. Only virtual
inheritance places a vptr before the first base. This model observes the
initialized words from the first base's four final ints through the four
ints after the derived marker. No virtual base access or value read from
the operand itself is required of an old client.
-/
namespace AbiLean.ApiVariants
namespace Inheritance

open AbiLean.Layout (alignUp)

inductive Bases where
  | single | left | virtualLeft | both | reversed | grown
  deriving DecidableEq

/-- Nonvirtual bases between VPayload and the derived members. All contain
    only ints. A virtual VLeft is allocated after the derived members. -/
def direct : Bases → List Nat
  | .single | .virtualLeft => []
  | .left => [41]
  | .both => [41, 47]
  | .reversed => [47, 41]
  | .grown => [41, 43]

inductive Edit where
  | add | addVirtual | remove | reorder | virtualize | flatten | grow
  deriving DecidableEq

def change : Edit → Bases × Bases
  | .add => (.single, .left)
  | .addVirtual => (.single, .virtualLeft)
  | .remove => (.left, .single)
  | .reorder => (.both, .reversed)
  | .virtualize => (.left, .virtualLeft)
  | .flatten => (.virtualLeft, .left)
  | .grow => (.left, .grown)

/-- Word displacement of the first base when preceded by an eight-byte
    vptr. Its alignment is the maximum of the operand's and int's. -/
def shift (alignment : Nat) : Nat := alignUp 8 (max 4 alignment) / 4

theorem shifts (a : Nat) (h : a ∈ [1, 2, 4, 8, 16]) :
    shift a = 2 ∨ shift a = 4 := by
  simp at h
  rcases h with rfl | rfl | rfl | rfl | rfl <;> decide

def start (q : Nat) (b : Bases) : Nat :=
  if b = .virtualLeft then q else 0

/-- Word indices are relative to alignUp(sizeof(operand), 4). At this
    origin a nonvirtual layout has the four words of VPayload::pad.
    None denotes unobserved storage, whose contents must never matter. -/
def image (q : Nat) (b : Bases) : List (Option Nat) :=
  List.replicate (start q b) none ++
    ([31, 32, 33, 34] ++ direct b ++ [53, 61, 62, 63, 64]).map some

def useLeft (e : Edit) : Bool := e == .remove || e == .reorder

/-- The old code adjusts to the first VLeft in the removal and reorder
    cases. Otherwise it uses mark, after the nonvirtual bases. -/
def index (q : Nat) (e : Edit) : Nat :=
  let old := (change e).1
  start q old + 4 + (if useLeft e then 0 else (direct old).length)

def read (q : Nat) (e : Edit) (b : Bases) : Option Nat :=
  (image q b)[index q e]?.join

/-- Neither the contents nor the length of the initial storage matter.
    On the virtual side this prefix can include the vptr and alignment gap.
    Both versions use the same absolute byte displacement
    `alignUp a.size 4 + 4 * index q e`. -/
theorem read_at_offset (a : Ty) (q : Nat) (e : Edit) (b : Bases)
    (initial : List (Option Nat)) (h : initial.length = alignUp a.size 4 / 4) :
    (initial ++ image q b)[alignUp a.size 4 / 4 + index q e]?.join = read q e b := by
  rw [List.getElem?_append_right (by rw [h]; exact Nat.le_add_right _ _)]
  simp [h, Nat.add_sub_cancel_left, read]

def expected (e : Edit) : Nat := if useLeft e then 41 else 53

def observe (q : Nat) (e : Edit) : Outcome :=
  let new := (change e).2
  { old := if read q e new = some (expected e) then .keeps else .breaks
    rebuilt := if useLeft e && !(direct new).contains 41 then .rejects else .accepts }

/-- The same address reads an initialized word in each object, and the
    second word is different. Neither padding nor an invalid pointer can
    be responsible for this witness. -/
theorem witness (q : Nat) (e : Edit) (hq : q = 2 ∨ q = 4) :
    read q e (change e).1 = some (expected e) ∧
    read q e (change e).2 ≠ none ∧
    read q e (change e).2 ≠ some (expected e) := by
  rcases hq with rfl | rfl <;> cases e <;> decide

theorem observed (a : Ty) (e : Edit) (h : a.align ∈ [1, 2, 4, 8, 16]) :
    (observe (shift a.align) e).old = .breaks ∧
    (observe (shift a.align) e).rebuilt = (if e = .remove then .rejects else .accepts) := by
  constructor
  · simp [observe, (witness _ e (shifts _ h)).2.2]
  · cases e <;> rfl

def edit : String → Option Edit
  | "base_add_nonvirtual" => some .add
  | "base_add_virtual" => some .addVirtual
  | "base_remove" => some .remove
  | "base_reorder" => some .reorder
  | "base_became_virtual" => some .virtualize
  | "base_became_nonvirtual" => some .flatten
  | "base_layout_changed" => some .grow
  | _ => none

end Inheritance

def Case.inheritance (c : Case) (a : Ty) : Option Outcome := do
  if !c.cxx || ![1, 2, 4, 8, 16].contains a.align then none else
    let e ← Inheritance.edit c.edit
    return Inheritance.observe (Inheritance.shift a.align) e

end AbiLean.ApiVariants
