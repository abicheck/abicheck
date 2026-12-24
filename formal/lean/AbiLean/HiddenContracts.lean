/- A view of the public declaration and exported name, plus optional results
   from a fixed old client. This projection excludes instructions, private
   protocols and all other checker inputs. The model assumes successful
   extraction and a verified loader diagnostic for a missing symbol. -/
namespace AbiLean.HiddenContracts

/-- A total two-way decision on the chosen evidence. True means incompatible. -/
def Exact {X O : Type} (observe : X → O) (broken : X → Bool) : Prop :=
  ∃ classify : O → Bool, ∀ x, classify (observe x) = broken x

theorem Exact.same_label {X O : Type} {observe : X → O} {broken : X → Bool}
    (h : Exact observe broken) (x y : X) (same : observe x = observe y) :
    broken x = broken y := by
  obtain ⟨classify, agrees⟩ := h
  rw [← agrees x, ← agrees y, same]

/-- On any domain an exact decision exists precisely when every observation
    class has one label. The reverse direction is an existence statement.
    The concrete finite model below also supplies an executable classifier. -/
theorem exact_iff_constant {X O : Type} (observe : X → O) (broken : X → Bool) :
    Exact observe broken ↔ ∀ x y, observe x = observe y → broken x = broken y := by
  constructor
  · exact Exact.same_label
  · classical
    intro h
    refine ⟨fun o => decide (∃ x, observe x = o ∧ broken x = true), ?_⟩
    intro y
    cases hy : broken y with
    | true => exact decide_eq_true ⟨y, rfl, hy⟩
    | false =>
      apply decide_eq_false
      rintro ⟨x, same, yes⟩
      exact Bool.noConfusion (yes.symm.trans ((h x y same).trans hy))

/- Fix the public projection and let each selector independently preserve
   or change its contract. Only actual selector results are observable.
   Restrictions tying two selectors together would change this domain. -/
namespace Independent

variable {α : Type}

def observe (schedule : List α) (changed : α → Bool) : List Bool :=
  schedule.map changed

/-- A semantic label even for infinite selector types. -/
noncomputable def incompatible (changed : α → Bool) : Bool := by
  classical
  exact decide (∃ s, changed s = true)

theorem exact_iff (schedule : List α) :
    Exact (observe schedule) incompatible ↔ ∀ s, s ∈ schedule := by
  classical
  constructor
  · intro exactness s
    apply Classical.byContradiction
    intro missing
    let hidden := fun t => decide (t = s)
    have equal : observe schedule hidden = observe schedule (fun _ => false) := by
      apply List.map_congr_left
      intro t ht
      exact decide_eq_false fun e => missing (e ▸ ht)
    have same := exactness.same_label _ _ equal
    have bad : incompatible hidden = true := decide_eq_true ⟨s, by simp [hidden]⟩
    rw [bad] at same
    simp [incompatible] at same
  · intro all
    refine ⟨fun outcomes => outcomes.any id, ?_⟩
    intro changed
    apply Bool.eq_iff_iff.mpr
    simp [observe, List.any_eq_true, incompatible, all]

private theorem length_bound {n : Nat} (xs : List Nat)
    (cover : ∀ i < n, i ∈ xs) : n ≤ xs.length := by
  induction n generalizing xs with
  | zero => exact Nat.zero_le _
  | succ n ih =>
    have h := cover n (Nat.lt_succ_self n)
    have lower := ih (xs.erase n) (fun i lt =>
      (List.mem_erase_of_ne (Nat.ne_of_lt lt)).mpr (cover i (Nat.lt_succ_of_lt lt)))
    rw [List.length_erase_of_mem h] at lower
    have := List.length_pos_of_mem h
    omega

theorem finite_minimum {n : Nat} :
    Exact (observe (List.finRange n)) incompatible ∧
    ∀ schedule : List (Fin n), Exact (observe schedule) incompatible → n ≤ schedule.length := by
  constructor
  · apply (exact_iff _).mpr
    intro s
    have lt : s.val < (List.finRange n).length := by simp
    have mem := List.getElem_mem lt
    rw [List.getElem_finRange] at mem
    exact mem
  · intro schedule h
    rw [← List.length_map (f := Fin.val)]
    apply length_bound
    intro i lt
    exact List.mem_map.mpr ⟨⟨i, lt⟩, (exact_iff _).mp h _, rfl⟩

theorem unbounded (schedule : List Nat) : ¬ Exact (observe schedule) incompatible := by
  intro h
  have := length_bound (n := schedule.length + 1) schedule (fun i _ => (exact_iff _).mp h i)
  omega

variable {β : Type}

/-- The change predicate factors through a known class map. All inputs in a
    class always agree, while different classes may change independently. -/
def byClass (key : α → β) (schedule : List α) (changed : β → Bool) : List Bool :=
  observe schedule (fun input => changed (key input))

theorem byClass_exact_iff (key : α → β) (schedule : List α) :
    Exact (byClass key schedule) incompatible ↔
      ∀ b, ∃ input ∈ schedule, key input = b := by
  have same : byClass key schedule = observe (schedule.map key) := by
    funext changed
    simp [byClass, observe, List.map_map, Function.comp_def]
  rw [same, exact_iff]
  simp only [List.mem_map]

/-- A verified representative for each class gives a minimum schedule, even
    for an infinite input domain. Equivalent spellings alone do not supply
    the assumption that every possible change is constant on each class. -/
theorem class_minimum {n : Nat} (key : α → Fin n) (representative : Fin n → α)
    (covers : ∀ b, key (representative b) = b) :
    Exact (byClass key ((List.finRange n).map representative)) incompatible ∧
    ∀ schedule, Exact (byClass key schedule) incompatible → n ≤ schedule.length := by
  constructor
  · apply (byClass_exact_iff _ _).mpr
    intro b
    have mem := (exact_iff _).mp (finite_minimum (n := n)).1 b
    exact ⟨_, List.mem_map_of_mem representative mem, covers b⟩
  · intro schedule exactness
    have full : ∀ b, b ∈ schedule.map key := fun b =>
      List.mem_map.mpr ((byClass_exact_iff _ _).mp exactness b)
    have lower := (finite_minimum (n := n)).2 _ ((exact_iff _).mpr full)
    simpa only [List.length_map] using lower

end Independent

/- Stateful protocols. A provider may answer the n-th call of a session
   differently, and one session of length m observes the calls 0..m-1. The
   selectors are therefore call positions, and a client reaches position n
   only by making the n calls before it. -/
namespace Session

/-- A session of length m decides every change confined to the first n calls
    exactly when it is at least that long. -/
theorem length_exact_iff (n m : Nat) :
    Exact (fun changed : Fin n → Bool =>
        (List.range m).map fun i => if h : i < n then changed ⟨i, h⟩ else false)
      (fun changed => (List.finRange n).any changed) ↔ n ≤ m := by
  constructor
  · intro exactness
    apply Classical.byContradiction
    intro short
    have lt : m < n := Nat.lt_of_not_le short
    let late : Fin n → Bool := fun i => decide (i.val = m)
    have same := exactness.same_label late (fun _ => false) (by
      apply List.map_congr_left
      intro i hi
      have := List.mem_range.mp hi
      have ne : i ≠ m := by omega
      simp [late, ne])
    have bad : (List.finRange n).any late = true := by
      apply List.any_eq_true.mpr
      refine ⟨⟨m, lt⟩, ?_, by simp [late]⟩
      have full := (Independent.exact_iff _).mp (Independent.finite_minimum (n := n)).1
      exact full _
    rw [bad] at same
    simp at same
  · intro enough
    refine ⟨fun outcomes => outcomes.any id, ?_⟩
    intro changed
    apply Bool.eq_iff_iff.mpr
    simp only [List.any_eq_true, List.mem_map, List.mem_range, id]
    constructor
    · rintro ⟨_, ⟨i, _, rfl⟩, yes⟩
      by_cases h : i < n
      · simp only [h, dite_true] at yes
        exact ⟨⟨i, h⟩, (Independent.exact_iff _).mp
          (Independent.finite_minimum (n := n)).1 _, yes⟩
      · simp [h] at yes
    · rintro ⟨i, _, yes⟩
      exact ⟨true, ⟨i.val, Nat.lt_of_lt_of_le i.isLt enough, by simp [yes]⟩, rfl⟩

end Session

/-- One documented promise per family that the prototype does not state. -/
inductive Family where
  | payload | variadic | callback | capacity | ownership
  | nullable | error | sized | alignment | lifecycle
  deriving DecidableEq

inductive Variant where
  | control | hidden | hidden0 | hiddenBoth | visible
  deriving DecidableEq

inductive Symbol where
  | entry | replacement
  deriving DecidableEq

/-- Family identifies the fixed public prototype, including the tagged
    pointer or ellipsis. The visible variant renames the entry point. -/
def publicView (f : Family) (v : Variant) : Family × Symbol :=
  (f, if v = .visible then .replacement else .entry)

def publicChanged (f : Family) (v : Variant) : Bool :=
  decide (publicView f v ≠ publicView f .control)

/-- False and true denote selector 0 and selector 1 respectively. -/
def alternate : Variant → Bool → Bool
  | .control | .visible => fun _ => false
  | .hidden => id
  | .hidden0 => Bool.not
  | .hiddenBoth => fun _ => true

/- Linux SysV AMD64 client setup. Two 32-bit words at byte offsets 0 and
   4 in the payload, or 17.0 in XMM0 and 29 in ESI with AL = 1. Both
   numeric values fit in the process exit code. The other clients check their
   promise themselves and exit with 17 when the library kept it, else 29.
   What each such client inspects is trusted code, not part of this model. -/
inductive Source where
  | word0 | word4 | xmm0 | esi | kept | broken

def readSource : Source → Nat
  | .word0 | .xmm0 | .kept => 17
  | .word4 | .esi | .broken => 29

def source : Family → Bool → Source
  | .payload, false => .word0
  | .payload, true => .word4
  | .variadic, false => .xmm0
  | .variadic, true => .esi
  | _, false => .kept
  | _, true => .broken

inductive Outcome where
  | returned (n : Nat)
  | missingSymbol
  deriving DecidableEq

def run (f : Family) (v : Variant) (selector : Bool) : Outcome :=
  match (publicView f v).2 with
  | .replacement => .missingSymbol
  | .entry => .returned (readSource (source f (alternate v selector)))

def clientChanged (f : Family) (v : Variant) (s : Bool) : Bool :=
  decide (run f v s ≠ .returned 17)

def incompatible (f : Family) (v : Variant) : Bool :=
  clientChanged f v false || clientChanged f v true

theorem incompatible_iff (f : Family) (v : Variant) :
    incompatible f v = true ↔ ∃ s, run f v s ≠ .returned 17 := by
  simp [incompatible, clientChanged, Bool.exists_bool]

theorem visible_detected (f : Family) (v : Variant) (h : publicChanged f v = true) :
    incompatible f v = true := by
  cases f <;> cases v <;> revert h <;> decide

/-- A schedule records raw outcomes in order. Repeats and omissions are allowed. -/
structure View where
  declaration : Family × Symbol
  results : List Outcome

def observe (f : Family) (schedule : List Bool) (v : Variant) : View :=
  ⟨publicView f v, schedule.map (run f v)⟩

def witnessed (view : View) : Bool :=
  decide (view.declaration ≠ publicView view.declaration.1 .control) ||
    view.results.any (fun x => decide (x ≠ .returned 17))

theorem witnessed_iff (f : Family) (schedule : List Bool) (v : Variant) :
    witnessed (observe f schedule v) = true ↔
      publicChanged f v = true ∨ ∃ s ∈ schedule, run f v s ≠ .returned 17 := by
  simp [witnessed, observe, publicChanged, List.any_eq_true, publicView]

theorem witnessed_sound (f : Family) (schedule : List Bool) (v : Variant)
    (hit : witnessed (observe f schedule v) = true) : incompatible f v = true := by
  rcases (witnessed_iff _ _ _).mp hit with visible | ⟨s, _, bad⟩
  · exact visible_detected f v visible
  · exact (incompatible_iff _ _).mpr ⟨s, bad⟩

theorem witnessed_exact (f : Family) (schedule : List Bool) (v : Variant)
    (full : false ∈ schedule ∧ true ∈ schedule) :
    witnessed (observe f schedule v) = incompatible f v := by
  apply Bool.eq_iff_iff.mpr
  refine ⟨witnessed_sound _ _ _, ?_⟩
  intro bad
  obtain ⟨s, h⟩ := (incompatible_iff _ _).mp bad
  have member : s ∈ schedule := by
    cases s
    · exact full.1
    · exact full.2
  exact (witnessed_iff _ _ _).mpr (.inr ⟨s, member, h⟩)

def hiddenAt (s : Bool) : Variant := if s then .hidden else .hidden0

theorem missed_break (f : Family) (schedule : List Bool) (s : Bool)
    (miss : s ∉ schedule) :
    observe f schedule (hiddenAt s) = observe f schedule .control ∧
    incompatible f (hiddenAt s) = true := by
  constructor
  · unfold observe
    congr 1
    · cases s <;> rfl
    · apply List.map_congr_left
      intro t ht
      have ne : t ≠ s := by rintro rfl; exact miss ht
      cases s <;> cases t <;> first | rfl | contradiction
  · cases f <;> cases s <;> decide

/-- Even adding the first raw result leaves a false alarm or a missed break
    for any total Boolean classifier. The empty schedule gives the same pair. -/
theorem unavoidable_error (f : Family) (schedule : List Bool)
    (miss : true ∉ schedule) (classify : View → Bool) :
    classify (observe f schedule .control) = true ∨
    classify (observe f schedule .hidden) = false := by
  have same : observe f schedule .hidden = observe f schedule .control :=
    (missed_break f schedule true miss).1
  rw [same]
  cases classify (observe f schedule .control) <;> simp

theorem incomplete_pair (f : Family) (schedule : List Bool)
    (partialRun : ¬ (false ∈ schedule ∧ true ∈ schedule)) :
    ∃ w, observe f schedule w = observe f schedule .control ∧ incompatible f w = true := by
  by_cases h : false ∈ schedule
  · exact ⟨_, missed_break f schedule true (fun ht => partialRun ⟨h, ht⟩)⟩
  · exact ⟨_, missed_break f schedule false h⟩

/-- A partial decision for this old client. Only feed this function a view
    obtained on the given schedule. An unselected call contributes no result. -/
def assess (schedule : List Bool) (view : View) : Option Bool :=
  if false ∈ schedule ∧ true ∈ schedule then some (witnessed view)
  else if witnessed view then some true else none

/-- The assessment reports a label exactly when all variants with the same
    declaration, exported name and ordered results on this schedule agree.
    This leaves a clean partial run undecided even if all its calls returned. -/
theorem assess_exact (f : Family) (schedule : List Bool) (v : Variant) (b : Bool) :
    assess schedule (observe f schedule v) = some b ↔
      ∀ w, observe f schedule w = observe f schedule v → incompatible f w = b := by
  unfold assess
  by_cases full : false ∈ schedule ∧ true ∈ schedule
  · simp only [if_pos full, Option.some.injEq]
    constructor
    · intro h w same
      rw [← witnessed_exact f schedule w full, same, h]
    · intro h
      exact (witnessed_exact f schedule v full).trans (h v rfl)
  simp only [if_neg full]
  by_cases hit : witnessed (observe f schedule v) = true
  · simp only [if_pos hit, Option.some.injEq]
    constructor
    · intro h w same
      exact (witnessed_sound f schedule w (same.symm ▸ hit)).trans h
    · intro h
      exact (witnessed_sound _ _ _ hit).symm.trans (h v rfl)
  simp only [if_neg hit, reduceCtorEq, false_iff]
  intro agrees
  have same : observe f schedule v = observe f schedule .control := by
    rw [witnessed_iff] at hit
    unfold observe
    congr 1
    · exact Decidable.byContradiction fun ne => hit (.inl (decide_eq_true ne))
    · apply List.map_congr_left
      intro s hs
      have old : run f .control s = .returned 17 := by cases f <;> rfl
      rw [old]
      exact Decidable.byContradiction fun ne => hit (.inr ⟨s, hs, ne⟩)
  obtain ⟨w, equal, bad⟩ := incomplete_pair f schedule full
  have safe : incompatible f .control = false := by cases f <;> decide
  have conflict := (agrees w (equal.trans same.symm)).trans (agrees .control same.symm).symm
  rw [safe, bad] at conflict
  contradiction

/-- Independent changes can affect either selector in isolation. -/
theorem schedule_exact_iff (f : Family) (schedule : List Bool) :
    Exact (observe f schedule) (incompatible f) ↔
      false ∈ schedule ∧ true ∈ schedule := by
  constructor
  · intro exactness
    apply Decidable.byContradiction
    intro missing
    obtain ⟨w, equal, bad⟩ := incomplete_pair f schedule missing
    rw [exactness.same_label w .control equal] at bad
    cases f <;> revert bad <;> decide
  · intro full
    exact ⟨witnessed, fun v => witnessed_exact f schedule v full⟩

theorem public_insufficient (f : Family) : ¬ Exact (publicView f) (incompatible f) := by
  intro h
  have same := h.same_label .control .hidden rfl
  cases f <;> revert same <;> decide

theorem two_suffice (f : Family) :
    Exact (observe f [false, true]) (incompatible f) :=
  (schedule_exact_iff _ _).mpr (by simp)

theorem two_necessary (f : Family) (schedule : List Bool)
    (h : Exact (observe f schedule) (incompatible f)) : 2 ≤ schedule.length := by
  have both := (schedule_exact_iff _ _).mp h
  cases schedule with
  | nil => simp at both
  | cons s tail =>
    cases tail with
    | nil => cases s <;> simp at both
    | cons => simp

end AbiLean.HiddenContracts
