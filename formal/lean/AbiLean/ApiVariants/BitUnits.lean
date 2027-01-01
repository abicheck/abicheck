/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiBasis.Layout.RecordRows
import AbiLean.ApiVariants.Types

/- AMD64 §3.1.2. The operand m precedes a zero-width unsigned int.
   The next three fields start from a fresh 32-bit unit. The observation
   is the named field access in the first object returned by v_items. -/
namespace AbiLean.ApiVariants.BitUnits
open AbiLean.ApiBasis.Record
open AbiLean.Layout (alignUp)

inductive Shape
  | plain | narrow | wider | full | spill | seven | splitB | splitC
  deriving DecidableEq

open Shape

def members : Shape → List Member
  | plain => [{ int32 "a" with rep := .unsigned }, b, bitsOf "c" 16]
  | narrow => [a 8, b, bitsOf "c" 16]
  | wider => [a 12, b, bitsOf "c" 16]
  | full => [a 16, b, bitsOf "c" 16]
  | spill => [a 17, b, bitsOf "c" 16]
  | seven => [a 7, b, bitsOf "c" 16]
  | splitB => [a 7, barrier, b, bitsOf "c" 16]
  | splitC => [a 16, b, barrier, bitsOf "c" 16]

def edit : String → Option (Shape × Shape)
  | "field_to_bitfield" => some (plain,narrow)
  | "bitfield_to_field" => some (narrow,plain)
  | "bitfield_width_absorbed" => some (narrow,wider)
  | "bitfield_width_shifts" => some (full,spill)
  | "bitfield_barrier_shifts" => some (seven,splitB)
  | "bitfield_barrier_absorbed" => some (splitC,full)
  | _ => none

def view (pos : Nat) (s : Shape) :=
  ((placeFrom false pos (members s)).filter fun p => p.1.name != "").map
    fun (m,o) => (m.name, o, m.width)

private theorem start_shift (m : Member) (h : m.size = 4 ∧ m.align = 4 ∧ m.count = 1)
    (k pos : Nat) : m.start false (32*k + pos) = 32*k + m.start false pos := by
  simp only [Member.start, h.1, h.2.1, alignUp]
  cases hw : m.bits with
  | none => simp; omega
  | some w =>
    cases w with
    | zero => simp; omega
    | succ n =>
      simp
      split <;> split <;> omega

private theorem place_shift (ms : List Member)
    (h : ∀ m ∈ ms, m.size = 4 ∧ m.align = 4 ∧ m.count = 1) (k pos : Nat) :
    placeFrom false (32*k + pos) ms =
      (placeFrom false pos ms).map (fun (m,o) => (m,32*k+o)) := by
  induction ms generalizing pos with
  | nil => rfl
  | cons m ms ih =>
    simp only [placeFrom, start_shift m (h m (by simp)), Nat.add_assoc, List.map_cons]
    rw [ih (fun n hn => h n (by simp [hn]))]

theorem shift (k : Nat) (s : Shape) :
    view (32*k) s = (view 0 s).map (fun (name,o,w) => (name,32*k+o,w)) := by
  have h : ∀ m ∈ members s, m.size = 4 ∧ m.align = 4 ∧ m.count = 1 := by
    cases s <;> simp [members, List.forall_mem_cons, a, b, bitsOf, int32, num, barrier]
  unfold view
  have eq := place_shift _ h k 0
  rw [Nat.add_zero] at eq
  rw [eq, List.filter_map, List.map_map, List.map_map]
  rfl

def outcome (x y : Shape) : Outcome :=
  { old := if view 0 x = view 0 y then .keeps else .breaks, rebuilt := .accepts }

theorem access_exact (pos : Nat) (x y : Shape) :
    (outcome x y).old = .keeps ↔
    view (barrier.start false pos) x = view (barrier.start false pos) y := by
  let k := (pos + 32 - 1) / 32
  have eq : barrier.start false pos = 32*k := Nat.mul_comm k 32
  rw [eq, shift, shift]
  let recover := fun t : String × Nat × Nat => (t.1,t.2.1 - 32*k,t.2.2)
  unfold outcome
  simp only
  split
  · rename_i h
    simp [h]
  · rename_i h
    simp only [reduceCtorEq, false_iff]
    intro same
    apply h
    simpa [List.map_map, Function.comp_def, recover, Nat.add_sub_cancel_left] using congrArg (List.map recover) same

end AbiLean.ApiVariants.BitUnits
