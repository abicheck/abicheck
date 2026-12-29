import AbiLean.HiddenContracts

namespace AbiLean.SysvCxxMemberPointers

open AbiLean.HiddenContracts

inductive Data
  | null | left | right
  deriving DecidableEq

inductive Method
  | null | direct | virtual
  deriving DecidableEq

inductive Probe
  | dataResult | methodResult | dataEncoding | methodEncoding
  deriving DecidableEq

abbrev Selection := Data × Method
abbrev Edit := Selection × Selection
abbrev Reading := Int × Int × Int

def dataValue : Data → Int
  | .null => 0
  | .left => 11
  | .right => 29

def methodValue : Method → Int
  | .null => 0
  | .direct => 329
  | .virtual => 229

def dataOffset (right : Int) : Data → Int
  | .null => -1
  | .left => 24 - right
  | .right => 8 + right

def methodWords (right : Int) : Method → Reading
  | .null => (0, 0, 0)
  | .direct => (1, right, 0)
  | .virtual => (2, right, 1)

def reading (probe : Probe) (selection : Selection) : Reading :=
  match probe with
  | .dataResult => (dataValue selection.1, 0, 0)
  | .methodResult => (methodValue selection.2, 0, 0)
  | .dataEncoding => (dataOffset 16 selection.1, 0, 0)
  | .methodEncoding => methodWords 16 selection.2

def observe (probes : List Probe) (edit : Edit) : List (Reading × Reading) :=
  probes.map fun q => (reading q edit.1, reading q edit.2)

def schedule : List Probe := [.dataResult, .methodResult]

def broken (e : Edit) : Bool := e.1 != e.2

def selections : List Selection :=
  [Data.null, .left, .right].flatMap fun d =>
    [Method.null, .direct, .virtual].map fun m => (d, m)

def edits : List Edit := selections.flatMap fun old => selections.map fun new => (old, new)

theorem complete (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨od, om⟩, ⟨nd, nm⟩⟩
  cases od <;> cases om <;> cases nd <;> cases nm <;> decide

theorem unique : edits.Nodup := by decide

theorem counts :
    (edits.filter broken).length = 72 ∧ (edits.filter (fun e => !broken e)).length = 9 := by
  decide

theorem detects : Exact (observe schedule) broken := by
  refine ⟨fun readings => readings.any fun (a, b) => a != b, ?_⟩
  intro ⟨⟨od, om⟩, ⟨nd, nm⟩⟩
  cases od <;> cases om <;> cases nd <;> cases nm <;> rfl

private def dataOnlyChange : Edit := ((.right, .virtual), (.null, .virtual))
private def methodOnlyChange : Edit := ((.right, .virtual), (.right, .direct))

private theorem noData (probes : List Probe) (result : .dataResult ∉ probes)
    (encoding : .dataEncoding ∉ probes) : ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (dataOnlyChange.1, dataOnlyChange.1) =
      observe probes dataOnlyChange := by
    apply List.map_congr_left
    intro p member
    cases p with
    | dataResult => exact False.elim (result member)
    | dataEncoding => exact False.elim (encoding member)
    | methodResult | methodEncoding => rfl
  cases exactness.same_label _ _ same

private theorem noMethod (probes : List Probe) (result : .methodResult ∉ probes)
    (encoding : .methodEncoding ∉ probes) : ¬ Exact (observe probes) broken := by
  intro exactness
  have same : observe probes (methodOnlyChange.1, methodOnlyChange.1) =
      observe probes methodOnlyChange := by
    apply List.map_congr_left
    intro p member
    cases p with
    | methodResult => exact False.elim (result member)
    | methodEncoding => exact False.elim (encoding member)
    | dataResult | dataEncoding => rfl
  cases exactness.same_label _ _ same

theorem minimum (probes : List Probe) (exactness : Exact (observe probes) broken) :
    schedule.length ≤ probes.length := by
  cases probes with
  | nil => exact False.elim (noData [] (by simp) (by simp) exactness)
  | cons head rest =>
    cases rest with
    | nil =>
      cases head with
      | dataResult => exact False.elim (noMethod [.dataResult] (by decide) (by decide) exactness)
      | dataEncoding => exact False.elim (noMethod [.dataEncoding] (by decide) (by decide) exactness)
      | methodResult => exact False.elim (noData [.methodResult] (by decide) (by decide) exactness)
      | methodEncoding => exact False.elim (noData [.methodEncoding] (by decide) (by decide) exactness)
    | cons _ _ => simp [schedule]

def label (v : Selection) : String :=
  (match v.1 with | .null => "null-" | .left => "left-" | .right => "right-") ++
    (match v.2 with | .null => "null" | .direct => "direct" | .virtual => "virtual")

inductive Layout
  | leftFirst | rightFirst
  deriving DecidableEq

def rightOffset : Layout → Int
  | .leftFirst => 16
  | .rightFirst => 0

theorem field_offset_recovers_adjustment (layout : Layout) :
    methodWords (rightOffset layout) .virtual =
      (2, dataOffset (rightOffset layout) .right - 8, 1) := by
  cases layout <;> decide

def layoutLabel : Layout → String
  | .leftFirst => "left-first"
  | .rightFirst => "right-first"

def layouts : List Layout := [.leftFirst, .rightFirst]

def layoutEdits : List (Layout × Layout) :=
  layouts.flatMap fun old => layouts.map fun new => (old, new)

theorem layouts_complete (e : Layout × Layout) : e ∈ layoutEdits := by
  rcases e with ⟨old, new⟩
  cases old <;> cases new <;> decide

theorem layouts_unique : layoutEdits.Nodup := by decide

def observeLayout (probes : List Unit) (e : Layout × Layout) : List (Int × Int) :=
  probes.map fun _ => (dataOffset (rightOffset e.1) .right, dataOffset (rightOffset e.2) .right)

def layoutBroken (e : Layout × Layout) : Bool := e.1 != e.2

theorem layout_detects : Exact (observeLayout [()]) layoutBroken := by
  refine ⟨fun values => values.any fun (a, b) => a != b, ?_⟩
  intro ⟨a, b⟩
  cases a <;> cases b <;> rfl

theorem layout_minimum (probes : List Unit) (exactness : Exact (observeLayout probes) layoutBroken) :
    1 ≤ probes.length := by
  cases probes with
  | nil => cases exactness.same_label (.leftFirst, .leftFirst) (.leftFirst, .rightFirst) rfl
  | cons _ _ => simp

end AbiLean.SysvCxxMemberPointers
