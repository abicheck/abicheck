import AbiLean.HiddenContracts

/- Layouts with two direct branches, one retained virtual base per branch,
   and a third virtual base reachable through zero, one, or both branches. -/
namespace AbiLean.SysvCxxIndirectMembership

open AbiLean.HiddenContracts

inductive Layout
  | absent | left | right | shared
  deriving DecidableEq

inductive Query
  | leftWidth | rightWidth | channelWidth
  deriving DecidableEq

abbrev Edit := Layout × Layout

def width : Query → Layout → Nat
  | .leftWidth, .left | .leftWidth, .shared => 24
  | .rightWidth, .right | .rightWidth, .shared => 24
  | .channelWidth, _ => 40
  | _, _ => 16

def observe (qs : List Query) (e : Edit) : List (Nat × Nat) :=
  qs.map fun q => (width q e.1, width q e.2)

def broken (e : Edit) : Bool := e.1 != e.2

def schedule : List Query := [.leftWidth, .rightWidth]

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun observations => observations.any fun (a, b) => a != b, ?_⟩
  intro ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem needs_left (qs : List Query) (missing : .leftWidth ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have indistinguishable : observe qs (.absent, .absent) = observe qs (.absent, .left) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | leftWidth => exact False.elim (missing member)
    | rightWidth | channelWidth => rfl
  cases exactness.same_label (.absent, .absent) (.absent, .left) indistinguishable

theorem needs_right (qs : List Query) (missing : .rightWidth ∉ qs) :
    ¬ Exact (observe qs) broken := by
  intro exactness
  have indistinguishable : observe qs (.absent, .absent) = observe qs (.absent, .right) := by
    apply List.map_congr_left
    intro q member
    cases q with
    | rightWidth => exact False.elim (missing member)
    | leftWidth | channelWidth => rfl
  cases exactness.same_label (.absent, .absent) (.absent, .right) indistinguishable

theorem minimum (qs : List Query) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => exact False.elim (needs_left [] (by simp) exactness)
  | cons first rest =>
    cases rest with
    | nil =>
      cases first with
      | leftWidth => exact False.elim (needs_right [.leftWidth] (by decide) exactness)
      | rightWidth => exact False.elim (needs_left [.rightWidth] (by decide) exactness)
      | channelWidth => exact False.elim (needs_left [.channelWidth] (by decide) exactness)
    | cons _ _ => simp [schedule]

def layouts : List Layout := [.absent, .left, .right, .shared]

def edits : List Edit := layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem unique : edits.Nodup := by decide

def label : Layout → String
  | .absent => "absent"
  | .left => "left"
  | .right => "right"
  | .shared => "shared"

def witness : Edit → String
  | (.absent, .absent) | (.left, .left) | (.right, .right) | (.shared, .shared) => ""
  | (.left, .right) | (.right, .left) => "indirect-virtual-base-relocation"
  | (.absent, _) | (_, .shared) => "indirect-virtual-base-insertion"
  | _ => "indirect-virtual-base-removal"

theorem witness_marks_breaks (e : Edit) : (witness e != "") = broken e := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> rfl

theorem witness_counts :
    (edits.filter fun e => witness e == "").length = 4 ∧
    (edits.filter fun e => witness e == "indirect-virtual-base-insertion").length = 5 ∧
    (edits.filter fun e => witness e == "indirect-virtual-base-removal").length = 5 ∧
    (edits.filter fun e => witness e == "indirect-virtual-base-relocation").length = 2 := by
  decide

end AbiLean.SysvCxxIndirectMembership
