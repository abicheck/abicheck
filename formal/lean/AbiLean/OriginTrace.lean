/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginPlan
import AbiLean.DiscoverStrace

/-!
# Relate a descriptor-annotated trace to the discovery tape

Only the normalized text is proposed by a preprocessor. The checker
reconstructs every line of the annotated input, including the final LF.
The choice of file rows does not depend on the predicted ABI result.
-/
namespace AbiLean.OriginTrace
set_option maxRecDepth 4096
open DiscoverStrace
open DiscoverTape (Effect effects)
open OriginPlan (keep)

structure Row where
  plain : Effect
  actual : String
  deriving DecidableEq

private def kind (s : String) : Option Token → Option Effect
  | some .literal => some (some s)
  | some (.cache ..) => some none
  | _ => none

def fileOp (s : String) := kind s (lex s)

private theorem noLine : fileOp "" = none := by decide

attribute [local irreducible] fileOp
def picked (s : String) := (fileOp s).filter keep

def ordinary (pipe : Nat) (s : String) : String :=
  if s.startsWith "writev(2, " then
    "writev(2<pipe:[" ++ toString pipe ++ "]>, " ++ s.drop "writev(2, ".length
  else if s.startsWith "openat(AT_FDCWD, " then
    "openat(AT_FDCWD</>, " ++ s.drop "openat(AT_FDCWD, ".length
  else s

attribute [local irreducible] ordinary
def render (pipe : Nat) : List String → List Row → Option (List String)
  | [],rows => if rows.isEmpty then some [] else none
  | s :: ss,rows => match picked s with
    | none => (render pipe ss rows).map (ordinary pipe s :: ·)
    | some e => match rows with
      | [] => none
      | r :: rs => if r.plain = e then (render pipe ss rs).map (r.actual :: ·) else none

inductive Lines (pipe : Nat) : List String → List Row → List String → Prop
  | nil : Lines pipe [] [] []
  | other {s ss rows raw} (skip : picked s = none) (tail : Lines pipe ss rows raw) :
      Lines pipe (s :: ss) rows (ordinary pipe s :: raw)
  | file {s ss row rows raw} (take : picked s = some row.plain) (tail : Lines pipe ss rows raw) :
      Lines pipe (s :: ss) (row :: rows) (row.actual :: raw)

variable {pipe : Nat} {ss raw : List String} {rows : List Row}
  {b : OwnerPlacement.Bases} {ev : AliasModel.Event} {items : List Item}

theorem render_iff : render pipe ss rows = some raw ↔ Lines pipe ss rows raw := by
  constructor
  · induction ss generalizing rows raw with
    | nil => cases rows <;> simp [render]; rintro rfl; exact .nil
    | cons s ss ih =>
      rw [render]
      cases eq : picked s with
      | none =>
        rintro h
        obtain ⟨_,rest,rfl⟩ := Option.map_eq_some'.mp h
        exact .other eq (ih rest)
      | some e =>
        cases rows with
        | nil => simp
        | cons r rs =>
          simp only
          split
          · rintro h
            obtain ⟨_,rest,rfl⟩ := Option.map_eq_some'.mp h
            exact .file (by subst e; assumption) (ih rest)
          · simp
  · intro h
    induction h with
    | nil => rfl
    | other skip _ ih => simp [render,skip,ih]
    | file take _ ih => simp [render,take,ih]

theorem Lines.ordered (h : Lines pipe ss rows raw) :
    ss.length = raw.length ∧ (rows.map Row.actual).Sublist raw ∧
    rows.map Row.plain = (ss.filterMap fileOp).filter keep := by
  induction h with
  | nil => exact ⟨rfl,.slnil,rfl⟩
  | @other s ss rows raw skip _ ih =>
    refine ⟨congrArg Nat.succ ih.1,.cons _ ih.2.1,?_⟩
    unfold picked at skip
    cases k : fileOp s <;> simp [k,Option.filter] at skip
    · simp [k,ih.2.2]
    · simp [k,skip,ih.2.2]
  | @file s ss row rows raw take _ ih =>
    refine ⟨congrArg Nat.succ ih.1,.cons₂ _ ih.2.1,?_⟩
    simp only [picked,Option.filter_eq_some] at take
    obtain ⟨a,d⟩ := take
    change fileOp s = some row.plain at a
    simp [a,d,ih.2.2]

private theorem op {s : String} {a : Action} (ok : Record b ev s a) :
    fileOp s = match a with | .emit i => i.getRight? | _ => none := by
  obtain ⟨t,x,y⟩ := ok
  unfold fileOp
  refine Eq.trans (congrArg (kind s) x) ?_
  cases t <;> simp only [Valid] at y
  all_goals
    repeat obtain ⟨_,y⟩ := y
    try subst a
    rfl

theorem project (ok : DiscoverStrace.Lines b ev ss items) :
    ss.filterMap fileOp = effects items := by
  induction ok with
  | last recd =>
    simp [op recd,noLine,effects]
  | ignore recd _ ih => simp [op recd,ih]
  | @keep s ss i items recd _ ih =>
    unfold effects at *
    cases i <;> simp [op recd,ih,Sum.getRight?]

private theorem rowEq {x y : Row} (h : x.plain = y.plain) (k : x.actual = y.actual) :
    x = y := by cases x; cases y; simp_all

theorem Lines.unique {other : List Row} (a : Lines pipe ss rows raw)
    (b : Lines pipe ss other raw) : rows = other := by
  generalize hx : raw = raw' at b
  induction a generalizing other raw' with
  | nil => cases b; rfl
  | other skip _ ih =>
    cases b with
    | other _ rest => exact ih _ (List.cons.inj hx).2 rest
    | file take _ => simp [skip] at take
  | file take _ ih =>
    cases b with
    | other skip _ => simp [skip] at take
    | file found rest =>
      rw [ih _ (List.cons.inj hx).2 rest]
      exact congrArg (· :: _) (rowEq (Option.some.inj (take.symm.trans found)) (List.cons.inj hx).1)

end AbiLean.OriginTrace
