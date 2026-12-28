import AbiLean.HiddenContracts

/- Width and one retained conversion in the bounded SysV AMD64 layout
   with a vptr, two int-sized virtual bases, and at most one inserted base. -/
namespace AbiLean.SysvCxxVirtualMembership

open AbiLean.HiddenContracts

inductive Edit where
  | stable (slot : Option (Fin 3))
  | insert (slot : Fin 3)
  | remove (slot : Fin 3)
  deriving DecidableEq

inductive Query
  | width | retainedA
  deriving DecidableEq

def widths : Edit → Nat × Nat
  | .stable none => (16, 16)
  | .stable (some _) => (24, 24)
  | .insert _ => (16, 24)
  | .remove _ => (24, 16)

def retainedA : Edit → Nat
  | .stable _ => 10
  | .insert slot => if slot = 0 then 30 else 10
  | .remove slot => if slot = 0 then 20 else 10

def broken : Edit → Bool
  | .stable _ => false
  | .insert _ | .remove _ => true

def observe (schedule : List Query) (edit : Edit) : List (Nat × Nat) :=
  schedule.map fun q =>
    match q with
    | .width => widths edit
    | .retainedA => (10, retainedA edit)

def schedule : List Query := [.width]

theorem width_detects : Exact (observe schedule) broken := by
  refine ⟨fun observations => observations.any (fun (a, b) => a != b), ?_⟩
  intro edit
  cases edit with
  | stable slot => cases slot <;> rfl
  | insert _ => rfl
  | remove _ => rfl

/-- Appending a base can leave all retained-A observations unchanged. -/
theorem without_width (probes : List Query) (missing : .width ∉ probes) :
    ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (.stable none) = observe probes (.insert 2) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | width => exact False.elim (missing member)
    | retainedA => rfl
  have conflict := exactness.same_label (.stable none) (.insert 2) same
  cases conflict

theorem minimum (probes : List Query) (exactness : Exact (observe probes) broken) :
    schedule.length ≤ probes.length := by
  cases probes with
  | nil => exact False.elim (without_width [] (by simp) exactness)
  | cons _ _ => simp [schedule]

def edits : List Edit :=
  ((List.finRange 3).flatMap fun slot => [Edit.insert slot, Edit.remove slot]) ++
    (.stable none :: (List.finRange 3).map (fun i => .stable (some i)))

private theorem slot_in_range (slot : Fin 3) : slot ∈ List.finRange 3 := by
  have lt : slot.val < (List.finRange 3).length := by simp
  have h := List.getElem_mem lt
  rw [List.getElem_finRange] at h
  exact h

theorem complete (e : Edit) : e ∈ edits := by
  cases e with
  | stable slot =>
    cases slot with
    | none => simp [edits]
    | some i => exact List.mem_append_right _ (List.mem_cons_of_mem _ (List.mem_map_of_mem _ (slot_in_range i)))
  | insert i => exact List.mem_append_left _ (List.mem_flatMap.mpr ⟨i, slot_in_range i, by simp⟩)
  | remove i => exact List.mem_append_left _ (List.mem_flatMap.mpr ⟨i, slot_in_range i, by simp⟩)

theorem unique : edits.Nodup := by decide

def label : Edit → String
  | .stable none => "control-0"
  | .stable (some i) => s!"control-{i.val + 1}"
  | .insert i => s!"virtual-base-insertion-{i.val}"
  | .remove i => s!"virtual-base-removal-{i.val}"

end AbiLean.SysvCxxVirtualMembership
