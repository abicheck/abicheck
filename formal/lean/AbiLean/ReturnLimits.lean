/- SPDX-License-Identifier: Apache-2.0 -/
import Std

/-!
# Divergence and finite evidence for a broken return guarantee

The fixed baseline always returns. The replacement has no input. Its only
obligation here is to return eventually. A missing response is a behavioral
regression only when that promise is part of the contract.

All syntax below is finite. Data size, computation time and certificate
length have no fixed upper bound. There is no nontermination oracle.
`eval` is a terminating Lean function. Its budget measures approximation
depth and also bounds the candidate indices inspected in a search. A finite
budget returning `none` says nothing about divergence.

The first result concerns checkers expressible in the language defined here.
The transfer theorem states the additional premises for another setting.
The last result handles a closed deterministic machine with a finite list
of all its states.
-/
namespace AbiLean.ReturnLimits

/-- Finite binary trees, including the unary encodings of naturals. -/
inductive Data where
  | nil
  | pair (left right : Data)
  deriving DecidableEq

open Data

def number : Nat → Data
  | 0 => nil
  | n+1 => pair nil (number n)

/-- A finite tree program. Composition passes the result of the first
program to the second. The iterator's body returns nil or a pair.
A nil flag in the pair stops with its payload, any other flag continues
on the payload. Search runs bounded trials at increasing depths. -/
inductive Prog where
  | input
  | lit (d : Data)
  | fork (a b : Prog)
  | seq (a b : Prog)
  | left
  | right
  | branch (onNil onPair : Prog)
  | iter (body : Prog)
  | search (test : Prog)

/-- The code is ordinary data. No call to an evaluator occurs in quoting. -/
def code : Prog → Data
  | .input => pair (number 0) nil
  | .lit d => pair (number 1) d
  | .fork a b => pair (number 2) (pair (code a) (code b))
  | .seq a b => pair (number 3) (pair (code a) (code b))
  | .left => pair (number 4) nil
  | .right => pair (number 5) nil
  | .branch a b => pair (number 6) (pair (code a) (code b))
  | .iter a => pair (number 7) (code a)
  | .search a => pair (number 8) (code a)

private def depth : Data → Nat
  | nil => 0
  | pair _ r => depth r + 1

private theorem number_depth (n : Nat) : depth (number n) = n := by
  induction n <;> simp_all [number, depth]

private theorem number_eq (m n : Nat) : number m = number n ↔ m = n := by
  constructor
  · intro h
    simpa [number_depth] using congrArg depth h
  · exact congrArg number

theorem code_injective (p q : Prog) : code p = code q → p = q := by
  induction p generalizing q <;> cases q <;> simp [code, number_eq]
  all_goals first
    | assumption
    | (rename_i ih _; exact ih _)
    | (rename_i ih₁ ih₂ _ _; exact fun a b => ⟨ih₁ _ a, ih₂ _ b⟩)

/-- A successful test returns nil. At depth k+1 the search tries the
first k natural numbers, each to depth k. A test that loops on an
earlier number cannot block a later certificate. -/
def eval : Nat → Prog → Data → Option Data
  | 0, _, _ => none
  | _+1, .input, x => some x
  | _+1, .lit d, _ => some d
  | k+1, .fork a b, x =>
    (eval k a x).bind fun u => (eval k b x).bind fun v => some (pair u v)
  | k+1, .seq a b, x => (eval k a x).bind (eval k b)
  | _+1, .left, x => some (match x with | nil => nil | pair l _ => l)
  | _+1, .right, x => some (match x with | nil => nil | pair _ r => r)
  | k+1, .branch a b, x => match x with
    | nil => eval k a x
    | pair .. => eval k b x
  | k+1, .iter body, x =>
    (eval k body x).bind fun out => match out with
      | nil => some nil
      | pair nil y => some y
      | pair (pair ..) y => eval k (.iter body) y
  | k+1, .search test, x =>
    if (List.range k).any (fun n => decide (eval k test (pair x (number n)) = some nil))
    then some nil else none

private def Extends (x y : Option Data) : Prop := ∀ v, x = some v → y = some v

private theorem bind_extends {x y : Option Data} {f g : Data → Option Data}
    (first : Extends x y) (next : ∀ t, Extends (f t) (g t)) :
    Extends (x.bind f) (y.bind g) := by
  intro v h
  obtain ⟨t,ht,last⟩ := Option.bind_eq_some.mp h
  exact Option.bind_eq_some.mpr ⟨t,first _ ht,next _ _ last⟩

private theorem more (k : Nat) (p : Prog) (x : Data) :
    Extends (eval k p x) (eval (k+1) p x) := by
  induction k generalizing p x with
  | zero => intro v impossible; cases impossible
  | succ k ih =>
    cases p <;> simp only [eval]
    case fork => exact bind_extends (ih _ _) fun _ =>
      bind_extends (ih _ _) (fun _ _ h => h)
    case seq => exact bind_extends (ih _ _) (ih _)
    case branch => cases x <;> exact ih _ _
    case iter =>
      apply bind_extends (ih _ _)
      intro out
      cases out with
      | nil => exact fun _ h => h
      | pair flag y =>
        cases flag
        · exact fun _ h => h
        · exact ih _ _
    case search =>
      intro v accepted
      simp only [Option.ite_none_right_eq_some, List.any_eq_true, List.mem_range,
        decide_eq_true_eq] at accepted ⊢
      obtain ⟨⟨n,lt,accept⟩,eq⟩ := accepted
      exact ⟨⟨n,Nat.lt_succ_of_lt lt,ih _ _ _ accept⟩,eq⟩
    all_goals exact fun _ h => h

theorem stable {k m : Nat} {p : Prog} {x v : Data}
    (ok : eval k p x = some v) (le : k ≤ m) : eval m p x = some v := by
  induction le with
  | refl => exact ok
  | step h ih => exact more _ p x v ih

def Returns (p : Prog) (x y : Data) : Prop := ∃ k, eval k p x = some y

def Halts (p : Prog) (x : Data) : Prop := ∃ y, Returns p x y

theorem unique_result {p : Prog} {x y z : Data}
    (a : Returns p x y) (b : Returns p x z) : y = z := by
  obtain ⟨k,h⟩ := a
  obtain ⟨m,g⟩ := b
  exact Option.some.inj ((stable h (Nat.le_max_left k m)).symm.trans
    (stable g (Nat.le_max_right k m)))

theorem compose (a b : Prog) (x y : Data) :
    Returns (.seq a b) x y ↔ ∃ v, Returns a x v ∧ Returns b v y := by
  constructor
  · rintro ⟨k,h⟩
    cases k with
    | zero => cases h
    | succ k =>
      rw [eval] at h
      obtain ⟨v,h₁,h₂⟩ := Option.bind_eq_some.mp h
      exact ⟨v,⟨k,h₁⟩,⟨k,h₂⟩⟩
  · rintro ⟨v,⟨k,h₁⟩,⟨m,h₂⟩⟩
    refine ⟨max k m + 1,?_⟩
    rw [eval, stable h₁ (Nat.le_max_left k m)]
    exact stable h₂ (Nat.le_max_right k m)

theorem starts_with {a : Prog} {x v : Data} (start : Returns a x v) (b : Prog) :
    Halts (.seq a b) x ↔ Halts b v := by
  constructor
  · rintro ⟨y,h⟩
    obtain ⟨z,hz,endRun⟩ := (compose _ _ _ _).mp h
    exact ⟨y,unique_result hz start ▸ endRun⟩
  · rintro ⟨y,h⟩
    exact ⟨y,(compose _ _ _ _).mpr ⟨v,start,h⟩⟩

/-! ## The closed counterexample to any proposed checker -/

/-- Returning does have a finite witness: the successful evaluation depth. -/
theorem return_certificate (p : Prog) :
    Halts p nil ↔ ∃ k, (eval k p nil).isSome = true := by
  constructor
  · rintro ⟨y,k,ok⟩
    exact ⟨k,by rw [ok]; rfl⟩
  · rintro ⟨k,ok⟩
    cases h : eval k p nil with
    | none => simp [h] at ok
    | some y => exact ⟨y,k,h⟩

/-- A baseline with a successful return on the fixed input nil. -/
def baseline : Prog := .lit nil

theorem baseline_ok : Returns baseline nil nil := ⟨1,rfl⟩

def Regression (replacement : Prog) : Prop :=
  Returns baseline nil nil ∧ ¬ Halts replacement nil

theorem regression_iff (p : Prog) : Regression p ↔ ¬ Halts p nil :=
  ⟨And.right, fun h => ⟨baseline_ok,h⟩⟩

/-- One code as an argument, embedded *literally* in the new program.
This is a finite syntax tree, with no reference to itself. -/
def close (p : Prog) : Prog := .seq (.lit (code p)) p

/-- Make code for a composition with a literal prefix from ordinary
tree operations. The two tags are 3 (composition) and 1 (literal). -/
def makeClosedCode : Prog :=
  .fork (.lit (number 3)) (.fork (.fork (.lit (number 1)) .input) .input)

theorem quotation (p : Prog) :
    Returns makeClosedCode (code p) (code (close p)) := ⟨4,rfl⟩

def diagonal (test : Prog) : Prog := close (.seq makeClosedCode test)

/-- The test is run on the exact description of the closed program.
This crucial equation is derived from the interpreter, not postulated. -/
theorem diagonal_iff (test : Prog) :
    Halts (diagonal test) nil ↔ Halts test (code (diagonal test)) := by
  let p := Prog.seq makeClosedCode test
  have literal : Returns (.lit (code p)) nil (code p) := ⟨1,rfl⟩
  exact (starts_with literal p).trans (starts_with (quotation p) test)

/-- There is no program that halts precisely on the encodings of the
replacements that lose the return guarantee. -/
theorem no_semidecider (test : Prog) :
    ¬ ∀ p, Halts test (code p) ↔ Regression p := by
  intro exact
  have paradox : Halts (diagonal test) nil ↔ ¬ Halts (diagonal test) nil :=
    (diagonal_iff test).trans ((exact _).trans (regression_iff _))
  have diverges : ¬ Halts (diagonal test) nil := fun h => paradox.mp h h
  exact diverges (paradox.mpr diverges)

/-- An index represents any finite, effectively enumerable witness,
including a finite derivation with locally checkable steps. The verifier
itself may even run forever on invalid indices. -/
def Accepts (verifier : Prog) (p : Prog) (n : Nat) : Prop :=
  Returns verifier (pair (code p) (number n)) nil

/-- Bounded dovetailing implements the existential quantifier over all
finite witnesses. Any acceptance needs some finite index and depth. -/
theorem search_iff (verifier p : Prog) :
    Halts (.search verifier) (code p) ↔ ∃ n, Accepts verifier p n := by
  constructor
  · rintro ⟨y,k,h⟩
    cases k with
    | zero => cases h
    | succ k =>
      simp only [eval, Option.ite_none_right_eq_some, List.any_eq_true,
        List.mem_range, decide_eq_true_eq] at h
      obtain ⟨⟨n,_,accepted⟩,_⟩ := h
      exact ⟨n,k,accepted⟩
  · rintro ⟨n,k,h⟩
    refine ⟨nil,max (n+1) k + 1,?_⟩
    simp only [eval, Option.ite_none_right_eq_some, List.any_eq_true,
      List.mem_range, decide_eq_true_eq]
    exact ⟨⟨n,Nat.le_max_left _ _,stable h (Nat.le_max_right _ _)⟩,trivial⟩

/-- No finite-witness scheme recognizable in this language is both
sound and complete for loss of the return guarantee. No bound on the
size of the certificates is assumed. -/
theorem no_exact_certificates (verifier : Prog) :
    ¬ ∀ p, (∃ n, Accepts verifier p n) ↔ Regression p := by
  intro exact
  exact no_semidecider (.search verifier) fun p =>
    (search_iff verifier p).trans (exact p)

/-- For each sound verifier, the construction produces a definite
miss: a divergent replacement with no accepted finite witness. -/
theorem missed_break (verifier : Prog)
    (sound : ∀ p n, Accepts verifier p n → Regression p) :
    let p := diagonal (.search verifier)
    Regression p ∧ ∀ n, ¬ Accepts verifier p n := by
  let p := diagonal (.search verifier)
  have search : Halts p nil ↔ ∃ n, Accepts verifier p n :=
    (diagonal_iff _).trans (search_iff verifier p)
  have diverges : ¬ Halts p nil := by
    intro h
    obtain ⟨n,valid⟩ := search.mp h
    exact (sound p n valid).2 h
  exact ⟨⟨baseline_ok,diverges⟩, fun n valid => diverges (search.mpr ⟨n,valid⟩)⟩

/-- Transfer to another domain requires an actual reduction of the
unbounded regression and the ability to run its verification relation
on translated instances. Neither premise assumes the verifier is exact.
A certificate index can encode both its data and any enumeration trace. -/
theorem transfer {Instance : Type} (translate : Prog → Instance)
    (broken : Instance → Prop) (verify : Instance → Nat → Prop)
    (preserves : ∀ p, Regression p ↔ broken (translate p))
    (executable : ∃ v, ∀ p n, Accepts v p n ↔ verify (translate p) n) :
    ¬ ∀ i, (∃ n, verify i n) ↔ broken i := by
  rintro exact
  obtain ⟨v,hv⟩ := executable
  apply no_exact_certificates v
  intro p
  exact (exists_congr (hv p)).trans ((exact _).trans (preserves p).symm)

/-! ## Positive comparison: a finite closed deterministic system

A complete configuration must include every part of the environment
that can influence the next step. The model assumes a total successor
and a Boolean stop predicate. After a stop the successor is immaterial.
The state inventory may be enormous and it may contain duplicates.
Bounding the word size of a machine alone does not establish coverage of
all configurations, e.g. if the environment supplies an unbounded stream.
-/
namespace FiniteMachine

variable {S : Type}

/-- Among the first n+1 configurations, two coincide if the supplied
list of length n covers them. The list need not be minimal. -/
private theorem repeat_in [DecidableEq S] (n : Nat) (states : List S)
    (size : states.length = n) (xs : Nat → S) (covered : ∀ i ≤ n, xs i ∈ states) :
    ∃ i j, i < j ∧ j ≤ n ∧ xs i = xs j := by
  induction n generalizing states xs with
  | zero =>
    have mem := covered 0 (by omega)
    rw [List.eq_nil_of_length_eq_zero size] at mem
    cases mem
  | succ n ih =>
    by_cases seen : (List.range (n+1)).any (fun i => decide (xs 0 = xs (i+1))) = true
    · obtain ⟨i,mem,eq⟩ := List.any_eq_true.mp seen
      have bound := List.mem_range.mp mem
      exact ⟨0,i+1,by omega,by omega,of_decide_eq_true eq⟩
    have first := covered 0 (by omega)
    have smaller : (states.erase (xs 0)).length = n := by
      rw [List.length_erase_of_mem first]
      omega
    have rest : ∀ i ≤ n, xs (i+1) ∈ states.erase (xs 0) := by
      intro i hi
      have ne : xs (i+1) ≠ xs 0 := fun eq =>
        seen (List.any_eq_true.mpr ⟨i,List.mem_range.mpr (by omega),decide_eq_true eq.symm⟩)
      exact (List.mem_erase_of_ne ne).mpr (covered _ (by omega))
    obtain ⟨i,j,before,bound,eq⟩ := ih _ smaller (fun i => xs (i+1)) rest
    exact ⟨i+1,j+1,by omega,by omega,eq⟩

variable (step : S → S) (initial : S) (stop : S → Bool)

def run : Nat → S
  | 0 => initial
  | k+1 => step (run k)

def Diverges : Prop := ∀ k, stop (run step initial k) = false

/-- Two times and the finite prefix before the second time certify a loop. -/
def Lasso (i j : Nat) : Prop :=
  i < j ∧ run step initial i = run step initial j ∧
  ∀ k < j, stop (run step initial k) = false

private theorem same_future {i j : Nat}
    (same : run step initial i = run step initial j) (k : Nat) :
    run step initial (i+k) = run step initial (j+k) := by
  induction k with
  | zero => exact same
  | succ k ih => exact congrArg step ih

/-- Determinism suffices for soundness even with infinitely many states. -/
theorem lasso_sound {i j : Nat} (loop : Lasso step initial stop i j) :
    Diverges step initial stop := by
  obtain ⟨before,same,live⟩ := loop
  intro n
  induction n using Nat.strongRecOn with
  | ind n ih =>
    by_cases early : n < j
    · exact live _ early
    have shift := same_future step initial same (n-j)
    rw [Nat.add_sub_of_le (by omega : j ≤ n)] at shift
    rw [← shift]
    exact ih _ (by omega)

variable [DecidableEq S] (states : List S)

theorem finite_certificates (covers : ∀ s, s ∈ states) :
    Diverges step initial stop ↔
    ∃ i j, j ≤ states.length ∧ Lasso step initial stop i j := by
  constructor
  · intro live
    obtain ⟨i,j,before,bound,eq⟩ :=
      repeat_in _ states rfl (run step initial) (fun _ _ => covers _)
    exact ⟨i,j,bound,before,eq,fun k _ => live k⟩
  · rintro ⟨_,_,_,loop⟩
    exact lasso_sound step initial stop loop

/-- Examine just the first n states (times 0 through n−1). -/
def noStop (n : Nat) : Bool :=
  (List.range n).all fun k => !(stop (run step initial k))

theorem decide_divergence (covers : ∀ s, s ∈ states) :
    noStop step initial stop states.length = true ↔ Diverges step initial stop := by
  simp only [noStop, List.all_eq_true, List.mem_range, Bool.not_eq_true']
  constructor
  · intro live
    obtain ⟨i,j,before,bound,eq⟩ :=
      repeat_in _ states rfl (run step initial) (fun _ _ => covers _)
    exact lasso_sound step initial stop (i := i) (j := j)
      ⟨before,eq,fun k hk => live k (by omega)⟩
  · exact fun live k _ => live k

end FiniteMachine
end AbiLean.ReturnLimits
