/- SPDX-License-Identifier: Apache-2.0 -/
import Std

namespace AbiLean.SysvContextual

abbrev Fact := Option Bool
abbrev Clause := List (Nat × Bool)

inductive Verdict where
  | breaking | compatible | unknown
  deriving DecidableEq, BEq

def proves (facts : List Fact) (clause : Clause) : Bool :=
  clause.all fun (index, value) => facts[index]?.join == some value

def verdict (breaking compatible : List Clause) (facts : List Fact) : Verdict :=
  if breaking.any (proves facts) then .breaking
  else if compatible.any (proves facts) then .compatible
  else .unknown

/-- The old observation must satisfy the supported baseline. -/
def witnessBreaks [DecidableEq α] (expected old replacement : α) : Bool :=
  decide (old = expected ∧ replacement ≠ expected)

def existentialBreak [DecidableEq α] (routes : List (α × α × α)) : Bool :=
  routes.any fun (expected, old, replacement) => witnessBreaks expected old replacement

theorem existentialBreak_iff [DecidableEq α] (routes : List (α × α × α)) :
    existentialBreak routes = true ↔
      ∃ expected old replacement, (expected, old, replacement) ∈ routes ∧
        old = expected ∧ replacement ≠ expected := by
  simp only [existentialBreak, List.any_eq_true]
  constructor
  · rintro ⟨⟨expected, old, replacement⟩, member, evidence⟩
    exact ⟨expected, old, replacement, member, of_decide_eq_true evidence⟩
  · rintro ⟨expected, old, replacement, member, evidence⟩
    exact ⟨(expected, old, replacement), member, decide_eq_true evidence⟩

/-- Admission checks in a declared closed lookup scope, before initialization. -/
def admitted (dependencies versions relocations : List Bool) : Bool :=
  (dependencies ++ versions ++ relocations).all id

theorem rejected_of_missing (dependencies versions relocations : List Bool)
    (missing : false ∈ dependencies ++ versions ++ relocations) :
    admitted dependencies versions relocations = false := by
  cases h : admitted dependencies versions relocations
  · rfl
  · have contradiction := (List.all_eq_true.mp h) false missing
    contradiction

theorem load_regression_in_closed_scope
    (oldDeps oldVersions oldRelocs newDeps newVersions newRelocs : List Bool)
    (baseline : admitted oldDeps oldVersions oldRelocs = true)
    (missing : false ∈ newDeps ++ newVersions ++ newRelocs) :
    witnessBreaks true (admitted oldDeps oldVersions oldRelocs)
      (admitted newDeps newVersions newRelocs) = true := by
  rw [baseline, rejected_of_missing newDeps newVersions newRelocs missing]
  decide

def completions : List Fact → List (List Fact)
  | [] => [[]]
  | some value :: facts => (completions facts).map (some value :: ·)
  | none :: facts => (completions facts).flatMap fun tail =>
      [some false :: tail, some true :: tail]

def Extends (prior full : List Fact) : Prop :=
  ∀ (index : Nat) (value : Bool),
    prior[index]?.join = some value → full[index]?.join = some value

theorem provedClausePersists (clause : Clause) {prior full : List Fact}
    (extension : Extends prior full) (known : proves prior clause = true) :
    proves full clause = true := by
  unfold proves at *
  rw [List.all_eq_true] at known ⊢
  intro term member
  have fact := known term member
  simp only [beq_iff_eq] at fact ⊢
  exact extension term.1 term.2 fact

theorem provedRulePersists (clauses : List Clause) {prior full : List Fact}
    (extension : Extends prior full) (known : clauses.any (proves prior) = true) :
    clauses.any (proves full) = true := by
  rw [List.any_eq_true] at known ⊢
  obtain ⟨clause, member, value⟩ := known
  exact ⟨clause, member, provedClausePersists clause extension value⟩

/-- Adding evidence cannot reverse a proved verdict when the full rules agree. -/
theorem verdictPersists (breaking compatible : List Clause) {prior full : List Fact}
    (extension : Extends prior full)
    (disjoint : (breaking.any (proves full) && compatible.any (proves full)) = false)
    (known : verdict breaking compatible prior ≠ .unknown) :
    verdict breaking compatible prior = verdict breaking compatible full := by
  by_cases breaks : breaking.any (proves prior) = true
  · simp [verdict, breaks, provedRulePersists breaking extension breaks]
  by_cases safe : compatible.any (proves prior) = true
  · have fullSafe := provedRulePersists compatible extension safe
    rw [fullSafe, Bool.and_true] at disjoint
    simp only [verdict, breaks, safe, fullSafe, disjoint, Bool.false_eq_true,
      if_false, if_true]
  · exact False.elim (known (by simp [verdict, breaks, safe]))

def conflictFree (breaking compatible : List Clause) (n : Nat) : Bool :=
  (completions (List.replicate n none)).all fun full =>
    !(breaking.any (proves full) && compatible.any (proves full))

/-- Identical available input cannot decide two opposite native outcomes. -/
theorem contextIsNecessary {Artifacts : Type} (decideFromBuilds : Artifacts → Bool)
    (oldContext newContext : Artifacts) (same : oldContext = newContext) :
    ¬ (decideFromBuilds oldContext = false ∧ decideFromBuilds newContext = true) := by
  rw [same]
  intro ⟨safe, broken⟩
  rw [safe] at broken
  contradiction

end AbiLean.SysvContextual
