/- With three distinct targets, two old-client selectors suffice to recover
   a permutation. The native pass checks this premise for both witness
   families, using independently linked frozen clients. -/
namespace AbiLean.SysvCxxPermutations

abbrev Position := Fin 3
abbrev Order := Position × Position × Position

def valid (p : Order) : Bool :=
  p.1 != p.2.1 && p.1 != p.2.2 && p.2.1 != p.2.2

def orders : List Order :=
  ((List.finRange 3).flatMap fun a =>
    (List.finRange 3).flatMap fun b =>
      (List.finRange 3).map fun c => (a, b, c)).filter valid

private theorem position_in_range (position : Position) : position ∈ List.finRange 3 := by
  have bound : position.val < (List.finRange 3).length := by simp
  have member := List.getElem_mem bound
  rw [List.getElem_finRange] at member
  exact member

theorem enumeration (p : Order) : p ∈ orders ↔ valid p = true := by
  simp [orders, List.mem_flatMap]
  exact fun _ => ⟨p.1, position_in_range _, p.2.1, position_in_range _,
    p.2.2, position_in_range _, rfl⟩

theorem cardinality : orders.length = 6 := by decide

def target (p : Order) (s : Position) : Position :=
  if s.val = 0 then p.1 else if s.val = 1 then p.2.1 else p.2.2

def observe (schedule : List Position) (p : Order) : List Position :=
  schedule.map (target p)

def selected : List Position := [0, 1]

def separates (schedule : List Position) : Bool :=
  orders.all fun a => orders.all fun b =>
    decide (observe schedule a ≠ observe schedule b ∨ a = b)

theorem sufficient : separates selected = true := by decide

theorem separates_observations (a b : Order) (ha : a ∈ orders) (hb : b ∈ orders)
    (same : observe selected a = observe selected b) : a = b := by
  have row := List.all_eq_true.mp sufficient a ha
  exact (of_decide_eq_true (List.all_eq_true.mp row b hb)).resolve_left (fun different => different same)

private theorem empty_fails : separates [] = false := by decide

private theorem singleton_fails (s : Position) : separates [s] = false := by
  have all : (List.finRange 3).all (fun i => decide (separates [i] = false)) = true := by
    decide
  exact of_decide_eq_true (List.all_eq_true.mp all s (position_in_range s))

theorem minimum (schedule : List Position) (h : separates schedule = true) :
    selected.length ≤ schedule.length := by
  cases schedule with
  | nil => rw [empty_fails] at h; cases h
  | cons s rest =>
    cases rest with
    | nil => rw [singleton_fails s] at h; cases h
    | cons _ _ => simp [selected]

/-- An unchanged branch of a diamond carries no extra information about the
    reordered branch. A native replay checks the unchanged-branch premise. -/
theorem minimum_with_fixed_branch {α : Type} (schedule : List Position) (fixed : α)
    (recovers : ∀ a ∈ orders, ∀ b ∈ orders,
      (observe schedule a, fixed) = (observe schedule b, fixed) → a = b) :
    selected.length ≤ schedule.length := by
  apply minimum
  apply List.all_eq_true.mpr
  intro a ha
  apply List.all_eq_true.mpr
  intro b hb
  by_cases same : observe schedule a = observe schedule b
  · exact decide_eq_true (Or.inr (recovers a ha b hb (congrArg (fun xs => (xs, fixed)) same)))
  · exact decide_eq_true (Or.inl same)

def reconstruct (sample : List Position) : List Position :=
  sample ++ ((List.finRange 3).filter fun p => !sample.contains p)

theorem reconstruction (p : Order) (hp : p ∈ orders) :
    reconstruct (observe selected p) = observe (List.finRange 3) p := by
  have all : orders.all (fun p =>
      decide (reconstruct (observe selected p) = observe (List.finRange 3) p)) = true := by
    decide
  exact of_decide_eq_true (List.all_eq_true.mp all p hp)

def baseline : Order := (0, 1, 2)

def detects (schedule : List Position) : Bool :=
  orders.all fun p =>
    decide ((observe schedule p = observe schedule baseline) ↔ p = baseline)

theorem detects_all_breaks : detects selected = true := by decide

private theorem empty_misses_break : detects [] = false := by decide

private theorem singleton_misses_break (s : Position) : detects [s] = false := by
  have all : (List.finRange 3).all (fun i => decide (detects [i] = false)) = true := by decide
  exact of_decide_eq_true (List.all_eq_true.mp all s (position_in_range s))

theorem detection_minimum (schedule : List Position) (h : detects schedule = true) :
    selected.length ≤ schedule.length := by
  cases schedule with
  | nil => rw [empty_misses_break] at h; cases h
  | cons s rest =>
    cases rest with
    | nil => rw [singleton_misses_break s] at h; cases h
    | cons _ _ => simp [selected]

end AbiLean.SysvCxxPermutations
