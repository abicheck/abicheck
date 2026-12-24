import AbiLean.HiddenContracts
import AbiLean.PackIndexing
import AbiLean.ProtocolTables

/- Selector classes and minimum schedules for a finite declared protocol.

   A protocol maps each selector to the contract facts (atoms) its call depends
   on. A change is any set of atoms, and a call breaks when the change meets its
   dependencies. The theorems speak about this declared model. They do not show
   that the declared dependencies match a C library, nor do they cover the
   whole C ABI. Selectors with an unknown contract are absent from the tables. -/
namespace AbiLean.ProtocolClasses

open AbiLean.HiddenContracts

section Generic

variable {σ α : Type}

/-- Whether the call with selector `s` breaks under the change `c`. -/
def broken (deps : σ → List α) (c : α → Bool) (s : σ) : Bool := (deps s).any c

theorem broken_iff (deps : σ → List α) (c : α → Bool) (s : σ) :
    broken deps c s = true ↔ ∃ a ∈ deps s, c a = true := by
  simp [broken, List.any_eq_true]

theorem broken_false_iff (deps : σ → List α) (c : α → Bool) (s : σ) :
    broken deps c s = false ↔ ∀ a ∈ deps s, c a = false := by
  simp [broken, List.any_eq_false]

/-- Facts outside the dependencies do not affect the outcome. Hence quantifying
    over all functions on atoms is the same as over sets of declared atoms. -/
theorem broken_congr (deps : σ → List α) (c d : α → Bool) (s : σ)
    (same : ∀ a ∈ deps s, c a = d a) : broken deps c s = broken deps d s := by
  apply Bool.eq_iff_iff.mpr
  rw [broken_iff, broken_iff]
  exact ⟨fun ⟨a, m, h⟩ => ⟨a, m, same a m ▸ h⟩, fun ⟨a, m, h⟩ => ⟨a, m, (same a m).symm ▸ h⟩⟩

/-- The outcome of a combined change follows from its parts. -/
theorem broken_union (deps : σ → List α) (c d : α → Bool) (s : σ) :
    broken deps (fun a => c a || d a) s = (broken deps c s || broken deps d s) := by
  apply Bool.eq_iff_iff.mpr
  simp only [Bool.or_eq_true, broken_iff]
  constructor
  · rintro ⟨a, m, h | h⟩
    · exact .inl ⟨a, m, h⟩
    · exact .inr ⟨a, m, h⟩
  · rintro (⟨a, m, h⟩ | ⟨a, m, h⟩)
    · exact ⟨a, m, .inl h⟩
    · exact ⟨a, m, .inr h⟩

/-! ### Classes -/

/-- Two selectors depend on the same set of atoms. -/
def Same (deps : σ → List α) (s t : σ) : Prop := ∀ a, a ∈ deps s ↔ a ∈ deps t

theorem same_equivalence (deps : σ → List α) : Equivalence (Same deps) where
  refl _ _ := Iff.rfl
  symm h a := (h a).symm
  trans h k a := (h a).trans (k a)

/-- The partition is sound and coarsest: selectors share a class exactly when
    no change separates them. -/
theorem same_iff_outcomes (deps : σ → List α) (s t : σ) :
    Same deps s t ↔ ∀ c, broken deps c s = broken deps c t := by
  classical
  constructor
  · intro h c
    apply Bool.eq_iff_iff.mpr
    rw [broken_iff, broken_iff]
    exact ⟨fun ⟨a, m, k⟩ => ⟨a, (h a).mp m, k⟩, fun ⟨a, m, k⟩ => ⟨a, (h a).mpr m, k⟩⟩
  · intro h a
    have single : ∀ u, broken deps (fun b => decide (b = a)) u = true ↔ a ∈ deps u := by
      intro u
      simp [broken_iff]
    rw [← single s, ← single t, h]

/-- A key that merges two selectors with different outcomes cannot predict
    the outcomes, whatever function is applied to it. -/
theorem merge_unsound {κ : Type} (deps : σ → List α) (key : σ → κ) (s t : σ)
    (merged : key s = key t) (apart : ¬ Same deps s t) :
    ¬ ∃ predict : (α → Bool) → κ → Bool, ∀ c u, predict c (key u) = broken deps c u := by
  rintro ⟨predict, h⟩
  exact apart ((same_iff_outcomes deps s t).mpr fun c => by rw [← h c s, ← h c t, merged])

/-! ### Objectives -/

/-- Raw outcomes of a schedule under one change. -/
def observe (deps : σ → List α) (S : List σ) (c : α → Bool) : List Bool :=
  Independent.observe S (broken deps c)

theorem observe_eq_iff (deps : σ → List α) (S : List σ) (c d : α → Bool) :
    observe deps S c = observe deps S d ↔ ∀ t ∈ S, broken deps c t = broken deps d t := by
  simp [observe, Independent.observe]

/-- The outcomes on `S` decide the outcome of every selector. -/
def Observes (deps : σ → List α) (S : List σ) : Prop :=
  ∀ s, Exact (observe deps S) (fun c => broken deps c s)

/-- The outcomes on `S` decide whether any selector breaks. -/
def Detects (deps : σ → List α) (S : List σ) : Prop :=
  Exact (observe deps S) (fun c => Independent.incompatible (broken deps c))

/-- The atoms of `s` are the union of the scheduled sets inside it. -/
def Spanned (deps : σ → List α) (S : List σ) (s : σ) : Prop :=
  ∀ a ∈ deps s, ∃ t ∈ S, a ∈ deps t ∧ deps t ⊆ deps s

theorem observes_iff_agreement (deps : σ → List α) (S : List σ) :
    Observes deps S ↔ ∀ c d, (∀ t ∈ S, broken deps c t = broken deps d t) →
      ∀ s, broken deps c s = broken deps d s := by
  simp only [Observes, exact_iff_constant, observe_eq_iff]
  exact ⟨fun h c d same s => h s c d same, fun h s c d same => h c d same s⟩

/-- A schedule suffices exactly when it spans every selector. The complement of
    `deps s`, with and without the uncovered atom, separates any other schedule. -/
theorem observes_iff (deps : σ → List α) (S : List σ) :
    Observes deps S ↔ ∀ s, Spanned deps S s := by
  classical
  rw [observes_iff_agreement]
  constructor
  · intro h s a mem
    apply Classical.byContradiction
    intro missing
    have agree := h (fun b => decide (b ∉ deps s)) (fun b => decide (b ∉ deps s ∨ b = a)) (by
      intro t ht
      apply Bool.eq_iff_iff.mpr
      simp only [broken_iff, decide_eq_true_eq]
      constructor
      · exact fun ⟨b, m, k⟩ => ⟨b, m, .inl k⟩
      · rintro ⟨b, m, k | rfl⟩
        · exact ⟨b, m, k⟩
        · apply Classical.byContradiction
          intro none
          exact missing ⟨t, ht, m, fun x hx =>
            Classical.byContradiction fun out => none ⟨x, hx, out⟩⟩) s
    have hit : broken deps (fun b => decide (b ∉ deps s ∨ b = a)) s = true :=
      (broken_iff _ _ _).mpr ⟨a, mem, by simp⟩
    have clean : broken deps (fun b => decide (b ∉ deps s)) s = false :=
      (broken_false_iff _ _ _).mpr fun b m => by simp [m]
    rw [hit, clean] at agree
    contradiction
  · intro span
    have step : ∀ c d, (∀ t ∈ S, broken deps c t = broken deps d t) →
        ∀ s, broken deps c s = true → broken deps d s = true := by
      intro c d same s bad
      obtain ⟨a, m, k⟩ := (broken_iff _ _ _).mp bad
      obtain ⟨t, ht, mt, sub⟩ := span s a m
      have bt := (same t ht).symm.trans ((broken_iff _ _ _).mpr ⟨a, mt, k⟩)
      obtain ⟨b, mb, kb⟩ := (broken_iff _ _ _).mp bt
      exact (broken_iff _ _ _).mpr ⟨b, sub mb, kb⟩
    intro c d same s
    exact Bool.eq_iff_iff.mpr ⟨step c d same s, step d c (fun t ht => (same t ht).symm) s⟩

/-- An explicit decoder: `s` breaks when a scheduled selector inside it broke. -/
theorem decoder (deps : σ → List α) (S : List σ) (h : Observes deps S) (c : α → Bool) (s : σ) :
    broken deps c s = true ↔ ∃ t ∈ S, deps t ⊆ deps s ∧ broken deps c t = true := by
  constructor
  · intro bad
    obtain ⟨a, m, k⟩ := (broken_iff _ _ _).mp bad
    obtain ⟨t, ht, mt, sub⟩ := (observes_iff _ _).mp h s a m
    exact ⟨t, ht, sub, (broken_iff _ _ _).mpr ⟨a, mt, k⟩⟩
  · rintro ⟨t, _, sub, bad⟩
    obtain ⟨a, m, k⟩ := (broken_iff _ _ _).mp bad
    exact (broken_iff _ _ _).mpr ⟨a, sub m, k⟩

/-- Every atom of any selector is an atom of a scheduled selector. -/
def Covers (deps : σ → List α) (S : List σ) : Prop :=
  ∀ s, ∀ a ∈ deps s, ∃ t ∈ S, a ∈ deps t

theorem detects_iff (deps : σ → List α) (S : List σ) : Detects deps S ↔ Covers deps S := by
  classical
  constructor
  · intro exactness s a mem
    apply Classical.byContradiction
    intro missing
    have equal : observe deps S (fun b => decide (b = a)) = observe deps S (fun _ => false) := by
      rw [observe_eq_iff]
      intro t ht
      have clean : broken deps (fun _ : α => false) t = false :=
        (broken_false_iff _ _ _).mpr fun _ _ => rfl
      rw [clean]
      refine (broken_false_iff _ _ _).mpr fun b m => ?_
      exact decide_eq_false fun e => missing ⟨t, ht, e ▸ m⟩
    have same := exactness.same_label _ _ equal
    have bad : Independent.incompatible (broken deps (fun b => decide (b = a))) = true :=
      decide_eq_true ⟨s, (broken_iff _ _ _).mpr ⟨a, mem, by simp⟩⟩
    have good : Independent.incompatible (broken deps (fun _ : α => false)) = false :=
      decide_eq_false (by simp [broken])
    simp only [bad, good] at same
    contradiction
  · intro cover
    refine ⟨fun outcomes => outcomes.any id, fun c => ?_⟩
    apply Bool.eq_iff_iff.mpr
    simp only [observe, Independent.observe, Independent.incompatible, List.any_map,
      List.any_eq_true, Function.comp_apply, id_eq, decide_eq_true_eq]
    constructor
    · exact fun ⟨t, _, bad⟩ => ⟨t, bad⟩
    · rintro ⟨s, bad⟩
      obtain ⟨a, m, k⟩ := (broken_iff _ _ _).mp bad
      obtain ⟨t, ht, mt⟩ := cover s a m
      exact ⟨t, ht, (broken_iff _ _ _).mpr ⟨a, mt, k⟩⟩

/-! ### Representatives -/

/-- Replacing each scheduled selector by an equivalent one keeps both objectives. -/
theorem representatives_preserve (deps : σ → List α) (rep : σ → σ)
    (same : ∀ s, Same deps s (rep s)) (S : List σ) :
    (Observes deps S ↔ Observes deps (S.map rep)) ∧
    (Detects deps S ↔ Detects deps (S.map rep)) := by
  have back : ∀ s, deps (rep s) ⊆ deps s := fun s a m => (same s a).mpr m
  have forth : ∀ s, deps s ⊆ deps (rep s) := fun s a m => (same s a).mp m
  constructor
  · rw [observes_iff, observes_iff]
    constructor
    · intro h s a m
      obtain ⟨t, ht, mt, sub⟩ := h s a m
      exact ⟨rep t, List.mem_map_of_mem rep ht, forth t mt, fun x hx => sub (back t hx)⟩
    · intro h s a m
      obtain ⟨_, listed, mt, sub⟩ := h s a m
      obtain ⟨t, ht, rfl⟩ := List.mem_map.mp listed
      exact ⟨t, ht, back t mt, fun x hx => sub (forth t hx)⟩
  · rw [detects_iff, detects_iff]
    constructor
    · intro h s a m
      obtain ⟨t, ht, mt⟩ := h s a m
      exact ⟨rep t, List.mem_map_of_mem rep ht, forth t mt⟩
    · intro h s a m
      obtain ⟨_, listed, mt⟩ := h s a m
      obtain ⟨t, ht, rfl⟩ := List.mem_map.mp listed
      exact ⟨t, ht, back t mt⟩

/-- One member of every class meets both objectives. -/
theorem one_per_class (deps : σ → List α) (S : List σ)
    (full : ∀ s, ∃ t ∈ S, Same deps s t) : Observes deps S ∧ Detects deps S := by
  constructor
  · rw [observes_iff]
    intro s a m
    obtain ⟨t, ht, same⟩ := full s
    exact ⟨t, ht, (same a).mp m, fun x hx => (same x).mpr hx⟩
  · rw [detects_iff]
    intro s a m
    obtain ⟨t, ht, same⟩ := full s
    exact ⟨t, ht, (same a).mp m⟩

/-! ### Lower bounds -/

/-- If no available item serves two requirements, each requirement needs its own. -/
theorem exclusive_length {κ τ : Type} (serves : κ → τ → Prop) (required : List κ)
    (available : List τ)
    (exclusive : required.Pairwise fun a b => ¬ ∃ t, serves a t ∧ serves b t)
    (served : ∀ a ∈ required, ∃ t ∈ available, serves a t) :
    required.length ≤ available.length := by
  classical
  by_cases empty : required = []
  · simp [empty]
  obtain ⟨a₀, m₀⟩ := List.exists_mem_of_ne_nil _ empty
  obtain ⟨t₀, _⟩ := served a₀ m₀
  let pick : κ → τ := fun a =>
    if h : ∃ t ∈ available, serves a t then h.choose else t₀
  have good : ∀ a ∈ required, pick a ∈ available ∧ serves a (pick a) := by
    intro a m
    have h := served a m
    simp only [pick, dif_pos h]
    exact h.choose_spec
  have distinct : (required.map pick).Nodup := by
    rw [List.Nodup, List.pairwise_map]
    exact exclusive.imp_of_mem fun ma mb no same =>
      no ⟨_, (good _ ma).2, same ▸ (good _ mb).2⟩
  have bound := PackIndexing.required_length (required.map pick) available distinct (by
    intro x hx
    obtain ⟨a, m, rfl⟩ := List.mem_map.mp hx
    exact (good a m).1)
  simpa using bound

/-- Some atom of `s` is in no selector with strictly fewer atoms. In
    particular `s` has an atom. -/
def Irreducible (deps : σ → List α) (s : σ) : Prop :=
  ∃ a ∈ deps s, ∀ t, a ∈ deps t → deps t ⊆ deps s → deps s ⊆ deps t

/-- A sufficient schedule contains a member of every irreducible class. -/
theorem irreducible_required (deps : σ → List α) (S : List σ) (h : Observes deps S)
    (s : σ) (irr : Irreducible deps s) : ∃ t ∈ S, Same deps s t := by
  obtain ⟨a, m, only⟩ := irr
  obtain ⟨t, ht, mt, sub⟩ := (observes_iff _ _).mp h s a m
  exact ⟨t, ht, fun x => ⟨fun hx => only t mt sub hx, fun hx => sub hx⟩⟩

theorem observes_lower_bound (deps : σ → List α) (I S : List σ)
    (irreducible : ∀ s ∈ I, Irreducible deps s)
    (distinct : I.Pairwise fun s t => ¬ Same deps s t) (h : Observes deps S) :
    I.length ≤ S.length := by
  apply exclusive_length (Same deps) I S
  · exact distinct.imp fun no ⟨u, hs, ht⟩ => no fun a => (hs a).trans (ht a).symm
  · exact fun s m => irreducible_required deps S h s (irreducible s m)

/-- Atoms of which no selector has two bound every detection schedule. -/
theorem detects_lower_bound (deps : σ → List α) (P : List α) (S : List σ)
    (packing : P.Pairwise fun a b => ¬ ∃ s, a ∈ deps s ∧ b ∈ deps s)
    (used : ∀ a ∈ P, ∃ s, a ∈ deps s) (h : Detects deps S) : P.length ≤ S.length := by
  refine exclusive_length (fun a s => a ∈ deps s) P S packing fun a m => ?_
  obtain ⟨s, ms⟩ := used a m
  exact (detects_iff _ _).mp h s a ms

private theorem filter_length_lt {τ : Type} (p q : τ → Bool) (xs : List τ)
    (imp : ∀ x, p x = true → q x = true) (x : τ) (mem : x ∈ xs)
    (yes : q x = true) (no : p x = false) : (xs.filter p).length < (xs.filter q).length := by
  have weak : ∀ ys : List τ, (ys.filter p).length ≤ (ys.filter q).length := by
    intro ys
    rw [← List.countP_eq_length_filter, ← List.countP_eq_length_filter]
    exact List.countP_mono_left fun y _ => imp y
  induction xs with
  | nil => simp at mem
  | cons y ys ih =>
    rcases List.mem_cons.mp mem with rfl | later
    · have := weak ys
      simp only [List.filter_cons, yes, no, if_true, Bool.false_eq_true, if_false,
        List.length_cons]
      omega
    · have rest := ih later
      by_cases hp : p y = true
      · simp only [List.filter_cons, hp, imp y hp, if_true, List.length_cons]
        omega
      · by_cases hq : q y = true <;>
          simp only [List.filter_cons, hp, hq, if_true, if_false, List.length_cons,
            Bool.false_eq_true] <;> omega

/-- On a finite selector domain the irreducible classes span all others. The
    descent is on the number of selectors contained in the current one. -/
theorem irreducible_sufficient (deps : σ → List α) (all S : List σ)
    (complete : ∀ s, s ∈ all)
    (full : ∀ s, Irreducible deps s → ∃ t ∈ S, Same deps s t) : Observes deps S := by
  classical
  rw [observes_iff]
  let size : σ → Nat := fun s => (all.filter fun t => decide (deps t ⊆ deps s)).length
  have main : ∀ n s, size s < n → Spanned deps S s := by
    intro n
    induction n with
    | zero => intro s lt; omega
    | succ n ih =>
      intro s lt a m
      by_cases irr : Irreducible deps s
      · obtain ⟨t, ht, same⟩ := full s irr
        exact ⟨t, ht, (same a).mp m, fun x hx => (same x).mpr hx⟩
      · have smaller : ∃ t, a ∈ deps t ∧ deps t ⊆ deps s ∧ ¬ deps s ⊆ deps t := by
          apply Classical.byContradiction
          intro none
          exact irr ⟨a, m, fun t mt sub =>
            Classical.byContradiction fun strict => none ⟨t, mt, sub, strict⟩⟩
        obtain ⟨t, mt, sub, strict⟩ := smaller
        have less : size t < size s := by
          apply filter_length_lt _ _ all _ s (complete s)
          · simp
          · simpa using strict
          · intro x hx
            have hx := of_decide_eq_true hx
            exact decide_eq_true fun y hy => sub (hx hy)
        obtain ⟨u, hu, mu, subu⟩ := ih t (by omega) a mt
        exact ⟨u, hu, mu, fun x hx => sub (subu hx)⟩
  exact fun s => main (size s + 1) s (Nat.lt_succ_self _)

/-! ### Builds: identifying a dependency set -/

/-- Which of the built changes break a caller with dependency set `D`. -/
def respond (B : List (α → Bool)) (D : List α) : List Bool := B.map D.any

/-- The responses determine every set of declared atoms. -/
def Identifies (atoms : List α) (B : List (α → Bool)) : Prop :=
  ∀ D E, D ⊆ atoms → E ⊆ atoms → respond B D = respond B E → ∀ a, a ∈ D ↔ a ∈ E

/-- Among the declared atoms, `c` changes exactly `a`. -/
def Singles (atoms : List α) (a : α) (c : α → Bool) : Prop :=
  c a = true ∧ ∀ b ∈ atoms, c b = true → b = a

theorem identifies_iff (atoms : List α) (B : List (α → Bool)) :
    Identifies atoms B ↔ ∀ a ∈ atoms, ∃ c ∈ B, Singles atoms a c := by
  classical
  constructor
  · intro h a m
    apply Classical.byContradiction
    intro missing
    have same : respond B atoms = respond B (atoms.filter fun b => decide (b ≠ a)) := by
      apply List.map_congr_left
      intro c hc
      apply Bool.eq_iff_iff.mpr
      simp only [List.any_eq_true, List.mem_filter, decide_eq_true_eq]
      constructor
      · rintro ⟨b, mb, k⟩
        by_cases e : b = a
        · subst e
          apply Classical.byContradiction
          intro none
          exact missing ⟨c, hc, k, fun x mx kx =>
            Classical.byContradiction fun ne => none ⟨x, ⟨mx, ne⟩, kx⟩⟩
        · exact ⟨b, ⟨mb, e⟩, k⟩
      · exact fun ⟨b, mb, k⟩ => ⟨b, mb.1, k⟩
    have := (h _ _ (fun _ hx => hx) (fun _ hx => (List.mem_filter.mp hx).1) same a).mp m
    simp at this
  · intro full
    have step : ∀ D E, D ⊆ atoms → E ⊆ atoms → respond B D = respond B E →
        ∀ a, a ∈ D → a ∈ E := by
      intro D E hD hE same a m
      obtain ⟨c, hc, hit, only⟩ := full a (hD m)
      have eq : D.any c = E.any c := (List.map_inj_left.mp same) c hc
      have yes : E.any c = true := eq ▸ List.any_eq_true.mpr ⟨a, m, hit⟩
      obtain ⟨b, mb, k⟩ := List.any_eq_true.mp yes
      exact only b (hE mb) k ▸ mb
    exact fun D E hD hE same a =>
      ⟨step D E hD hE same a, step E D hE hD same.symm a⟩

def single [DecidableEq α] (a : α) : α → Bool := fun b => decide (b = a)

/-- One build per atom identifies any dependency set, and no fewer do. -/
theorem builds_minimum [DecidableEq α] (atoms : List α) (distinct : atoms.Nodup) :
    Identifies atoms (atoms.map single) ∧
    ∀ B, Identifies atoms B → atoms.length ≤ B.length := by
  constructor
  · rw [identifies_iff]
    exact fun a m => ⟨single a, List.mem_map_of_mem single m, by simp [single],
      fun b _ k => of_decide_eq_true k⟩
  · intro B h
    apply exclusive_length (Singles atoms) atoms B
    · exact List.Pairwise.imp_of_mem (fun ma _ ne ⟨_, ha, hb⟩ => ne (hb.2 _ ma ha.1)) distinct
    · exact (identifies_iff _ _).mp h

/-! ### Independent classes -/

theorem Exact.pullback {X Y O : Type} {observe : Y → O} {bad : Y → Bool}
    (h : Exact observe bad) (f : X → Y) :
    Exact (fun x => observe (f x)) (fun x => bad (f x)) := by
  obtain ⟨classify, agrees⟩ := h
  exact ⟨classify, fun x => agrees (f x)⟩

/-- If every class has an atom of its own, class outcomes vary freely and
    `HiddenContracts.Independent.class_minimum` gives the detection minimum.

    This needs the private atoms. In a dependent table such as fcntl or prctl
    one selector may cover the atoms of several classes, and the number of
    classes is then no lower bound: see `class_count_is_no_bound`. -/
theorem independent_minimum {n : Nat} (deps : σ → List α) (key : σ → Fin n)
    (rep : Fin n → σ) (own : Fin n → α) (covers : ∀ b, key (rep b) = b)
    (classes : ∀ s, Same deps s (rep (key s)))
    (has : ∀ s, own (key s) ∈ deps s) (only : ∀ s b, own b ∈ deps s → b = key s) :
    Detects deps ((List.finRange n).map rep) ∧
    ∀ S, Detects deps S → n ≤ S.length := by
  classical
  obtain ⟨enough, least⟩ := Independent.class_minimum key rep covers
  constructor
  · have pulled := Exact.pullback enough (fun (c : α → Bool) b => broken deps c (rep b))
    have outcome : ∀ c s, broken deps c (rep (key s)) = broken deps c s := fun c s =>
      ((same_iff_outcomes _ _ _).mp (classes s) c).symm
    have label : ∀ c, Independent.incompatible (fun b => broken deps c (rep b)) =
        Independent.incompatible (broken deps c) := by
      intro c
      apply Bool.eq_iff_iff.mpr
      simp only [Independent.incompatible, decide_eq_true_eq]
      exact ⟨fun ⟨b, h⟩ => ⟨rep b, h⟩, fun ⟨s, h⟩ => ⟨key s, (outcome c s).trans h⟩⟩
    simpa only [Detects, observe, Independent.byClass, outcome, label] using pulled
  · intro S h
    apply least S
    let lift : (Fin n → Bool) → α → Bool := fun changed a =>
      decide (∃ b, own b = a ∧ changed b = true)
    have outcome : ∀ changed s, broken deps (lift changed) s = changed (key s) := by
      intro changed s
      apply Bool.eq_iff_iff.mpr
      simp only [broken_iff, lift, decide_eq_true_eq]
      constructor
      · rintro ⟨_, m, b, rfl, k⟩
        exact only s b m ▸ k
      · exact fun k => ⟨_, has s, key s, rfl, k⟩
    have label : ∀ changed, Independent.incompatible (broken deps (lift changed)) =
        Independent.incompatible changed := by
      intro changed
      apply Bool.eq_iff_iff.mpr
      simp only [Independent.incompatible, decide_eq_true_eq, outcome]
      exact ⟨fun ⟨s, k⟩ => ⟨key s, k⟩, fun ⟨b, k⟩ => ⟨rep b, (covers b).symm ▸ k⟩⟩
    have pulled := Exact.pullback h lift
    have rows : ∀ changed, observe deps S (lift changed) = Independent.byClass key S changed := by
      intro changed
      exact List.map_congr_left fun s _ => outcome changed s
    simpa only [label, rows] using pulled

/-- When every selector's handler changes on its own, nothing can be saved. -/
theorem per_selector_minimum {n : Nat} :
    Detects (fun s : Fin n => [s.val]) (List.finRange n) ∧
    ∀ S, Detects (fun s : Fin n => [s.val]) S → n ≤ S.length := by
  simpa using independent_minimum (fun s : Fin n => [s.val]) id id Fin.val
    (fun _ => rfl) (fun _ _ => Iff.rfl) (by simp) (fun s b h => Fin.ext (by simpa using h))

end Generic

/-! ### Executable partition and schedules -/

section Executable

variable {α : Type} [DecidableEq α] {n : Nat} (deps : Fin n → List α)

def within (s t : Fin n) : Bool := (deps s).all fun a => decide (a ∈ deps t)

def same (s t : Fin n) : Bool := within deps s t && within deps t s

theorem within_iff (s t : Fin n) : within deps s t = true ↔ deps s ⊆ deps t := by
  simp only [within, List.all_eq_true, decide_eq_true_eq]
  exact Iff.rfl

theorem same_iff (s t : Fin n) : same deps s t = true ↔ Same deps s t := by
  simp only [same, Bool.and_eq_true, within_iff]
  exact ⟨fun ⟨h, k⟩ _ => ⟨fun m => h m, fun m => k m⟩,
    fun h => ⟨fun a m => (h a).mp m, fun a m => (h a).mpr m⟩⟩

theorem mem_finRange (s : Fin n) : s ∈ List.finRange n := by
  have limit : s.val < (List.finRange n).length := by simp
  have mem := List.getElem_mem limit
  rw [List.getElem_finRange] at mem
  exact mem

/-- The first member of the class of `s`. -/
def representative (s : Fin n) : Fin n := ((List.finRange n).find? (same deps s)).getD s

theorem representative_same (s : Fin n) : Same deps s (representative deps s) := by
  unfold representative
  cases h : (List.finRange n).find? (same deps s) with
  | none => exact fun _ => Iff.rfl
  | some r => exact (same_iff _ _ _).mp (List.find?_some h)

theorem representative_eq_iff (s t : Fin n) :
    representative deps s = representative deps t ↔ Same deps s t := by
  constructor
  · intro h a
    exact (representative_same deps s a).trans (h ▸ (representative_same deps t a).symm)
  · intro h
    have pred : same deps s = same deps t := by
      funext u
      apply Bool.eq_iff_iff.mpr
      rw [same_iff, same_iff]
      exact ⟨fun k a => (h a).symm.trans (k a), fun k a => (h a).trans (k a)⟩
    have found : ((List.finRange n).find? (same deps t)).isSome = true :=
      List.find?_isSome.mpr ⟨t, mem_finRange t, (same_iff _ _ _).mpr fun _ => Iff.rfl⟩
    unfold representative
    rw [pred]
    obtain ⟨r, hr⟩ := Option.isSome_iff_exists.mp found
    simp [hr]

/-- One selector per class, in declaration order. -/
def classes : List (Fin n) :=
  (List.finRange n).filter fun s => decide (representative deps s = s)

def classId (s : Fin n) : Nat := 
  (classes deps).findIdx fun r => decide (r = representative deps s)

/-- Every selector has exactly one class, and it shares its atoms with it. -/
theorem partition_complete (s : Fin n) :
    representative deps s ∈ classes deps ∧ Same deps s (representative deps s) ∧
    ∀ r ∈ classes deps, Same deps s r → r = representative deps s := by
  refine ⟨?_, representative_same deps s, ?_⟩
  · refine List.mem_filter.mpr ⟨mem_finRange _, decide_eq_true ?_⟩
    exact (representative_eq_iff deps _ _).mpr fun a => (representative_same deps s a).symm
  · intro r hr h
    have fixed := of_decide_eq_true (List.mem_filter.mp hr).2
    exact fixed.symm.trans ((representative_eq_iff deps _ _).mpr fun a => (h a).symm)

theorem classes_distinct : (classes deps).Pairwise fun s t => ¬ Same deps s t := by
  have nodup : (List.finRange n).Pairwise (· ≠ ·) := by
    rw [List.pairwise_iff_getElem]
    intro i j hi hj lt
    simp only [List.getElem_finRange, ne_eq, Fin.ext_iff]
    simp
    omega
  refine List.Pairwise.imp_of_mem (fun {s t} hs ht ne h => ?_) (nodup.filter _)
  have fs := of_decide_eq_true (List.mem_filter.mp hs).2
  have ft := of_decide_eq_true (List.mem_filter.mp ht).2
  exact ne (fs.symm.trans (((representative_eq_iff deps _ _).mpr h).trans ft))

theorem classes_get (s : Fin n) :
    (classes deps)[classId deps s]? = some (representative deps s) := by
  have mem := (partition_complete deps s).1
  have lt := List.findIdx_lt_length_of_exists (p := fun r => decide (r = representative deps s))
    ⟨_, mem, decide_eq_true rfl⟩
  rw [classId, List.getElem?_eq_getElem lt]
  exact congrArg some (of_decide_eq_true (List.findIdx_getElem (w := lt)))

/-- The printed class numbers coincide exactly for equivalent selectors. -/
theorem classId_eq_iff (s t : Fin n) : classId deps s = classId deps t ↔ Same deps s t := by
  rw [← representative_eq_iff]
  constructor
  · intro h
    have := classes_get deps s
    rw [h, classes_get] at this
    exact (Option.some.inj this).symm
  · intro h
    simp only [classId, h]

def irreducible (s : Fin n) : Bool :=
  (deps s).any fun a => (List.finRange n).all fun t =>
    !(decide (a ∈ deps t) && within deps t s) || within deps s t

theorem irreducible_iff (s : Fin n) : irreducible deps s = true ↔ Irreducible deps s := by
  simp only [irreducible, List.any_eq_true, List.all_eq_true, Bool.or_eq_true,
    Bool.not_eq_true', Bool.and_eq_false_iff, decide_eq_false_iff_not]
  constructor
  · rintro ⟨a, m, h⟩
    refine ⟨a, m, fun t mt sub => ?_⟩
    rcases h t (mem_finRange t) with (no | no) | yes
    · exact absurd mt no
    · rw [(within_iff _ _ _).mpr sub] at no
      contradiction
    · exact (within_iff _ _ _).mp yes
  · rintro ⟨a, m, h⟩
    refine ⟨a, m, fun t _ => ?_⟩
    by_cases mt : a ∈ deps t
    · cases sub : within deps t s with
      | false => exact .inl (.inr rfl)
      | true => exact .inr ((within_iff _ _ _).mpr (h t mt ((within_iff _ _ _).mp sub)))
    · exact .inl (.inl mt)

def observationSchedule : List (Fin n) := (classes deps).filter (irreducible deps)

/-- For every finite table the computed schedule is sufficient and shortest. -/
theorem observation_minimum :
    Observes deps (observationSchedule deps) ∧
    ∀ S, Observes deps S → (observationSchedule deps).length ≤ S.length := by
  constructor
  · apply irreducible_sufficient deps (List.finRange n) _ mem_finRange
    intro s ⟨a, m, only⟩
    obtain ⟨mem, eq, _⟩ := partition_complete deps s
    refine ⟨_, List.mem_filter.mpr ⟨mem, (irreducible_iff _ _).mpr ?_⟩, eq⟩
    exact ⟨a, (eq a).mp m, fun t mt sub x hx =>
      only t mt (fun y hy => (eq y).mpr (sub hy)) ((eq x).mpr hx)⟩
  · intro S h
    exact observes_lower_bound deps _ S
      (fun s m => (irreducible_iff _ _).mp (List.mem_filter.mp m).2)
      ((classes_distinct deps).filter _) h

/-- Executable form of `Covers`. -/
def covers (S : List (Fin n)) : Bool :=
  (List.finRange n).all fun s => (deps s).all fun a => S.any fun t => decide (a ∈ deps t)

theorem covers_iff (S : List (Fin n)) : covers deps S = true ↔ Covers deps S := by
  simp only [covers, List.all_eq_true, List.any_eq_true, decide_eq_true_eq, Covers]
  exact ⟨fun h s => h s (mem_finRange s), fun h s _ => h s⟩

/-- No selector has two of the listed atoms, and each is in some selector. -/
def packs : List α → Bool
  | [] => true
  | a :: rest =>
    ((List.finRange n).any fun s => decide (a ∈ deps s)) &&
    ((List.finRange n).all fun s => !(decide (a ∈ deps s)) ||
      rest.all fun b => !(decide (b ∈ deps s))) && packs rest

theorem packs_sound (P : List α) (h : packs deps P = true) :
    (P.Pairwise fun a b => ¬ ∃ s, a ∈ deps s ∧ b ∈ deps s) ∧
    ∀ a ∈ P, ∃ s, a ∈ deps s := by
  induction P with
  | nil => simp
  | cons a rest ih =>
    simp only [packs, Bool.and_eq_true, List.any_eq_true, decide_eq_true_eq,
      List.all_eq_true, Bool.or_eq_true, Bool.not_eq_true', decide_eq_false_iff_not] at h
    obtain ⟨⟨⟨s, _, ms⟩, apart⟩, tail⟩ := h
    obtain ⟨pairs, used⟩ := ih tail
    refine ⟨List.pairwise_cons.mpr ⟨fun b mb ⟨u, ha, hb⟩ => ?_, pairs⟩, ?_⟩
    · rcases apart u (mem_finRange u) with no | no
      · exact no ha
      · exact no b mb hb
    · intro b mb
      rcases List.mem_cons.mp mb with rfl | later
      · exact ⟨s, ms⟩
      · exact used b later

/-- A covering schedule and a packing of equal size certify each other. -/
theorem detection_minimum (S : List (Fin n)) (P : List α) (cover : covers deps S = true)
    (pack : packs deps P = true) (size : P.length = S.length) :
    Detects deps S ∧ ∀ T, Detects deps T → S.length ≤ T.length := by
  obtain ⟨pairs, used⟩ := packs_sound deps P pack
  exact ⟨(detects_iff _ _).mpr ((covers_iff _ _).mp cover),
    fun T h => size ▸ detects_lower_bound deps P T pairs used h⟩

/-- Greedy packing. An atom found in fewer selectors is tried first. -/
def packing (atoms : List α) : List α :=
  let uses := fun a => (List.finRange n).countP fun s => decide (a ∈ deps s)
  let insert := fun a sorted =>
    sorted.takeWhile (fun b => decide (uses b < uses a)) ++
      a :: sorted.dropWhile (fun b => decide (uses b < uses a))
  (atoms.foldr insert []).foldl
    (fun P a => if packs deps (a :: P) then a :: P else P) []

/-- The first cover of size `k` in lexicographic order, built by adding
    candidates in order. The union of all remaining candidates prunes. -/
def firstCover : Nat → List (Fin n) → List (Fin n) → Option (List (Fin n))
  | 0, _, chosen => if covers deps chosen then some chosen else none
  | _ + 1, [], _ => none
  | k + 1, s :: rest, chosen =>
    if covers deps (chosen ++ s :: rest) then
      match firstCover k rest (chosen ++ [s]) with
      | some found => some found
      | none => firstCover (k + 1) rest chosen
    else none

/-- Search over the class representatives, starting at the packing size. The
    search itself needs no proof: `detection_minimum` checks its result. -/
def detectionSchedule (atoms : List α) : List (Fin n) :=
  let low := (packing deps atoms).length
  ((List.range (n + 1 - low)).findSome? fun extra =>
    firstCover deps (low + extra) (classes deps) []).getD (List.finRange n)

end Executable

/-! ### Declared tables -/

open AbiLean.ProtocolTables

/-- `shared` uses the declared atoms. In `perSelector` each handler changes on
    its own, so every selector is its own atom. -/
inductive Model where
  | shared | perSelector
  deriving DecidableEq

def models : List Model := [.shared, .perSelector]

theorem models_complete (m : Model) : m ∈ models := by cases m <;> decide

abbrev Selector (t : Table) : Type := Fin t.deps.length

def dependencies (t : Table) : Model → Selector t → List Nat
  | .shared => fun s => t.deps[s]
  | .perSelector => fun s => [s.val]

def atomNames (t : Table) : Model → List String
  | .shared => t.atoms
  | .perSelector => t.selectors

/-- Atom indices. One build per atom is the exported build schedule. -/
def buildSchedule (t : Table) (m : Model) : List Nat := List.range (atomNames t m).length

def detection (t : Table) (m : Model) : List (Selector t) :=
  detectionSchedule (dependencies t m) (buildSchedule t m)

def packed (t : Table) (m : Model) : List Nat := packing (dependencies t m) (buildSchedule t m)

/-- Names are unique, one row per selector, dependencies are declared atoms,
    and every atom occurs in some row. -/
def wellFormed (t : Table) : Bool :=
  decide t.selectors.Nodup && decide t.atoms.Nodup &&
  decide (t.selectors.length = t.deps.length) &&
  t.deps.all (fun row => row.all fun a => decide (a < t.atoms.length)) &&
  (List.range t.atoms.length).all fun a => t.deps.any fun row => decide (a ∈ row)

theorem tables_well_formed : ∀ t ∈ all, wellFormed t = true := by decide +kernel

def certified (t : Table) (m : Model) : Bool :=
  covers (dependencies t m) (detection t m) && packs (dependencies t m) (packed t m) &&
  decide ((packed t m).length = (detection t m).length)

theorem tables_certified : ∀ t ∈ all, ∀ m ∈ models, certified t m = true := by decide +kernel

/-- For each declared table and change model: the printed class numbers are the
    outcome classes, and the three printed schedules are sufficient and
    shortest among all schedules, including ones with repeats. -/
theorem exported_schedules (t : Table) (mem : t ∈ all) (m : Model) :
    (∀ s u, classId (dependencies t m) s = classId (dependencies t m) u ↔
      ∀ c, broken (dependencies t m) c s = broken (dependencies t m) c u) ∧
    (Observes (dependencies t m) (observationSchedule (dependencies t m)) ∧
      ∀ S, Observes (dependencies t m) S →
        (observationSchedule (dependencies t m)).length ≤ S.length) ∧
    (Detects (dependencies t m) (detection t m) ∧
      ∀ S, Detects (dependencies t m) S → (detection t m).length ≤ S.length) ∧
    (Identifies (buildSchedule t m) ((buildSchedule t m).map single) ∧
      ∀ B, Identifies (buildSchedule t m) B → (buildSchedule t m).length ≤ B.length) := by
  have checked := tables_certified t mem m (models_complete m)
  simp only [certified, Bool.and_eq_true, decide_eq_true_eq] at checked
  obtain ⟨⟨cover, pack⟩, size⟩ := checked
  exact ⟨fun s u => (classId_eq_iff _ s u).trans (same_iff_outcomes _ s u),
    observation_minimum _, detection_minimum _ _ _ cover pack size,
    builds_minimum _ (List.nodup_range _)⟩

/-- Selectors, classes, and the observation, detection and build minima. -/
def sizes (t : Table) (m : Model) : List Nat :=
  [t.deps.length, (classes (dependencies t m)).length,
    (observationSchedule (dependencies t m)).length, (detection t m).length,
    (buildSchedule t m).length]

theorem table_sizes : (all.map fun t => (t.name, models.map (sizes t))) =
    [("fcntl", [[27, 7, 6, 4, 10], [27, 27, 27, 27, 27]]),
     ("setsockopt", [[33, 6, 6, 6, 8], [33, 33, 33, 33, 33]]),
     ("prctl", [[15, 6, 5, 4, 5], [15, 15, 15, 15, 15]])] := by decide +kernel

/-- Dependent classes: fcntl has seven classes, and four selectors detect every
    declared change. In prctl four selectors detect all changes of six classes. -/
theorem class_count_is_no_bound :
    (∃ S, Detects (dependencies fcntl .shared) S ∧
      S.length < (classes (dependencies fcntl .shared)).length) ∧
    ∃ S, Detects (dependencies prctl .shared) S ∧
      S.length < (classes (dependencies prctl .shared)).length := by
  refine ⟨⟨_, (exported_schedules fcntl (by simp [all]) .shared).2.2.1.1, ?_⟩,
    ⟨_, (exported_schedules prctl (by simp [all]) .shared).2.2.1.1, ?_⟩⟩ <;>
  decide +kernel

/- The setsockopt classes, each with one private atom. -/
private def sockKey (s : Selector setsockopt) : Fin 6 :=
  Fin.ofNat' 6 (classId (dependencies setsockopt .shared) s)

private def sockRep (b : Fin 6) : Selector setsockopt :=
  (classes (dependencies setsockopt .shared)).getD b.val ⟨0, by decide⟩

private def sockOwn (b : Fin 6) : Nat :=
  (dependencies setsockopt .shared (sockRep b)).headD 0

/-- The classes of setsockopt are independent, so the earlier minimum for
    independent classes applies: its six classes need six selectors. -/
theorem setsockopt_minimum :
    Detects (dependencies setsockopt .shared) ((List.finRange 6).map sockRep) ∧
    ∀ S, Detects (dependencies setsockopt .shared) S → 6 ≤ S.length := by
  apply independent_minimum (key := sockKey) (own := sockOwn)
  · decide +kernel
  · have h : ∀ s, same (dependencies setsockopt .shared) s (sockRep (sockKey s)) = true := by
      decide +kernel
    exact fun s => (same_iff _ _ _).mp (h s)
  · decide +kernel
  · decide +kernel

/-- Independent handler changes: the full selector list is a minimum. -/
theorem per_selector_no_reduction (t : Table) :
    Detects (dependencies t .perSelector) (List.finRange t.deps.length) ∧
    ∀ S, Detects (dependencies t .perSelector) S → t.deps.length ≤ S.length :=
  per_selector_minimum

/-! ### Refuted merges -/

/-- The outcome of a named selector when the named atoms change. -/
def outcome (t : Table) (changed : List String) (selector : String) : Option Bool :=
  ((List.finRange t.deps.length).find? fun s =>
    decide (t.selectors[s.val]? = some selector)).map fun s =>
      broken (dependencies t .shared) (fun a =>
        ((t.atoms[a]?).map fun name => decide (name ∈ changed)).getD false) s

/-- Both payloads are eight bytes behind the same argument register. -/
theorem register_and_size_merge_refuted :
    outcome fcntl ["f_owner_ex.type"] "F_SETOWN_EX" = some true ∧
    outcome fcntl ["f_owner_ex.type"] "F_SET_RW_HINT" = some false := by decide +kernel

/-- Both options have the number 13, at different levels. -/
theorem option_number_merge_refuted :
    outcome setsockopt ["linger.l_onoff"] "SO_LINGER" = some true ∧
    outcome setsockopt ["linger.l_onoff"] "TCP_CONGESTION" = some false := by
  decide +kernel

/-- Both options write one `int` through the same argument. -/
theorem pointer_type_merge_refuted :
    outcome prctl ["pointee@PR_GET_PDEATHSIG"] "PR_GET_PDEATHSIG" = some true ∧
    outcome prctl ["pointee@PR_GET_PDEATHSIG"] "PR_GET_TSC" = some false := by decide +kernel

end AbiLean.ProtocolClasses
