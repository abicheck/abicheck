/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.FiniteViews

/-!
# The exact limit of compatibility testing by terminating probes

A probe may represent an entire client, input, environment and schedule.
A fixed contract compares a replacement's answer at **every** probe with
the baseline's answer there. All answers are total. The policy learns
about the replacement only by asking probes. It can reuse earlier answers
and choose its next probe in an arbitrary control state. No uniform time
or query bound is assumed.

This is a restriction on evidence. It does not rule out using source,
proofs of invariants or a separately justified reduction to a finite
domain. The last example deliberately has a trivial syntax-based check.
-/
namespace AbiLean.CoverageLimit

variable {I O S Z : Type}

def Preserves (base f : I → O) := ∀ i, f i = base i

def Agree (f g : I → O) (xs : List I) := ∀ i ∈ xs, f i = g i

/-- A distinguishing set for one fixed baseline in a specified family. -/
def Basis (D : (I → O) → Prop) (base : I → O) (xs : List I) :=
  ∀ f, D f → Agree f base xs → Preserves base f

inductive Move (I O S Z : Type) where
  | stop (label : Z)
  | ask (input : I) (resume : O → S)

/-- A finite run records its queries in order, including repetitions.
The only candidate-dependent transition supplies the actual answer. -/
inductive Run (policy : S → Move I O S Z) (f : I → O) : S → List I → Z → Prop
  | stop {s z} (done : policy s = .stop z) : Run policy f s [] z
  | ask {s i next xs z} (query : policy s = .ask i next)
      (tail : Run policy f (next (f i)) xs z) : Run policy f s (i :: xs) z

variable {policy : S → Move I O S Z} {s : S} {xs ys : List I} {z w : Z}
  {base f g : I → O} {D : (I → O) → Prop}

theorem Run.unique (a : Run policy f s xs z) (b : Run policy f s ys w) :
    xs = ys ∧ z = w := by
  induction a generalizing ys w with
  | stop done =>
    cases b with
    | stop last => exact ⟨rfl, Move.stop.inj (done.symm.trans last)⟩
    | ask q _ => rw [done] at q; contradiction
  | ask q _ ih =>
    cases b with
    | stop last => rw [last] at q; contradiction
    | ask q' tail =>
      obtain ⟨rfl,rfl⟩ := Move.ask.inj (q.symm.trans q')
      obtain ⟨rfl,rfl⟩ := ih tail
      exact ⟨rfl,rfl⟩

/-- Equality on the actual probes forces the entire adaptive transcript. -/
theorem Run.replay (a : Run policy f s xs z) (eq : Agree g f xs) :
    Run policy g s xs z := by
  induction a with
  | stop last => exact .stop last
  | @ask s i next xs z q tail ih =>
    refine .ask q ?_
    rw [eq i (List.mem_cons_self ..)]
    exact ih fun j h => eq j (List.mem_cons_of_mem _ h)

/-- The final label and decision rule may be arbitrarily rich. To
express unrestricted termination take budget to be constantly true. -/
def Testable (D : (I → O) → Prop) (base : I → O)
    (budget : Nat → Prop := fun _ => True) : Prop :=
  ∃ (S Z : Type) (policy : S → Move I O S Z) (start : S) (accept : Z → Prop),
    ∀ f, D f → ∃ xs z, Run policy f start xs z ∧ budget xs.length ∧
      (accept z ↔ Preserves base f)

/-- The baseline run alone must distinguish every non-preserving case. -/
theorem necessary {budget : Nat → Prop} (present : D base)
    (solves : Testable D base budget) :
    ∃ xs, Basis D base xs ∧ budget xs.length := by
  obtain ⟨_,_,_,_,_,test⟩ := solves
  obtain ⟨xs,z,run,bound,accept⟩ := test base present
  refine ⟨xs,?_,bound⟩
  intro f hf same
  obtain ⟨_,_,other,_,exact⟩ := test f hf
  obtain ⟨rfl,rfl⟩ := (run.replay same).unique other
  exact exact.mp (accept.mpr fun _ => rfl)

/-- An executable policy for an explicitly supplied suite and baseline.
Stop on the first mismatch. -/
def suite [DecidableEq O] (base : I → O) : Option (List I) → Move I O (Option (List I)) Bool
  | none => .stop false
  | some [] => .stop true
  | some (i :: rest) => .ask i (fun o => if o = base i then some rest else none)

theorem suite_run [DecidableEq O] (base f : I → O) (xs : List I) :
    ∃ ys z, Run (suite base) f (some xs) ys z ∧ ys.length ≤ xs.length ∧
      (z = true ↔ Agree f base xs) := by
  induction xs with
  | nil => exact ⟨[],true,.stop rfl,Nat.le_refl _,by simp [Agree]⟩
  | cons i xs ih =>
    by_cases eq : f i = base i
    · obtain ⟨ys,z,tail,le,correct⟩ := ih
      refine ⟨i :: ys,z,?_,Nat.succ_le_succ le,?_⟩
      · apply Run.ask (i := i) (next := fun o => if o = base i then some xs else none) rfl
        simpa [eq] using tail
      · simp [correct,Agree,eq]
    · refine ⟨[i],false,?_,by simp,by simp [Agree,eq]⟩
      apply Run.ask (i := i) (next := fun o => if o = base i then some xs else none) rfl
      simp only [if_neg eq]
      exact .stop rfl

theorem sufficient [DecidableEq O] {budget : Nat → Prop} (basis : Basis D base xs)
    (fits : ∀ k ≤ xs.length, budget k) : Testable D base budget := by
  refine ⟨_,_,suite base,some xs,(· = true),?_⟩
  intro f hf
  obtain ⟨ys,z,run,le,correct⟩ := suite_run base f xs
  exact ⟨ys,z,run,fits _ le,correct.trans
    ⟨basis _ hf,fun ok i _ => ok i⟩⟩

/-- The policy is only required to terminate separately on each input.
For this fixed-baseline problem its existence yields a uniform bound. -/
theorem testable_iff [DecidableEq O] (present : D base) :
    Testable D base ↔ ∃ xs, Basis D base xs := by
  constructor
  · rintro solve
    obtain ⟨xs,basis,_⟩ := necessary present solve
    exact ⟨xs,basis⟩
  · rintro ⟨xs,basis⟩
    exact sufficient basis (fun _ _ => trivial)

theorem budget_iff [DecidableEq O] (present : D base) (n : Nat) :
    Testable D base (· ≤ n) ↔ ∃ xs, Basis D base xs ∧ xs.length ≤ n :=
  ⟨necessary present,by
    rintro ⟨xs,basis,le⟩
    exact sufficient basis (fun _ small => Nat.le_trans small le)⟩

theorem exhaustive [DecidableEq O] (D : (I → O) → Prop) (base : I → O)
    (xs : List I) (domain : ∀ i, i ∈ xs) :
    Testable D base (· ≤ xs.length) :=
  sufficient (xs := xs) (fun _ _ ok i => ok i (domain i)) (fun _ le => le)

/-- Even on an infinite input domain, a finite family of behaviors
needs at most one distinguishing input per behavior. This is an
existence proof. It need not extract inputs from arbitrary programs. -/
theorem finite_family (base : I → O) (candidates : List (I → O)) :
    ∃ xs, Basis (· ∈ candidates) base xs ∧ xs.length ≤ candidates.length := by
  induction candidates with
  | nil => exact ⟨[],by intro f mem; contradiction,Nat.le_refl _⟩
  | cons f rest ih =>
    obtain ⟨xs,basis,le⟩ := ih
    by_cases bad : ∃ i, f i ≠ base i
    · obtain ⟨i,diff⟩ := bad
      refine ⟨i :: xs,?_,Nat.succ_le_succ le⟩
      intro g h ok
      rcases List.mem_cons.mp h with rfl | tail
      · exact (diff (ok _ (List.mem_cons_self ..))).elim
      · exact basis _ tail fun j hit => ok j (List.mem_cons_of_mem _ hit)
    · refine ⟨xs,?_,by simp; omega⟩
      intro g h ok
      rcases List.mem_cons.mp h with rfl | tail
      · exact fun i => Classical.byContradiction fun ne => bad ⟨i,ne⟩
      · exact basis _ tail ok

def transcript (f : I → O) (xs : List I) := xs.map (fun i => (i,f i))

/-- A finite transcript can be nominated separately for each candidate.
The check is an arbitrary predicate, so auxiliary evidence existentially
quantified inside it costs nothing. Its only information about the
candidate must come from the certified probes. -/
def Local (D claim : (I → O) → Prop) :=
  ∃ verify : List (I × O) → Prop,
    ∀ f, D f → (claim f ↔ ∃ xs, verify (transcript f xs))

theorem transcript_iff :
    transcript f xs = transcript g ys ↔ xs = ys ∧ Agree f g xs := by
  constructor
  · intro eq
    have same : xs = ys := by
      simpa [transcript,List.map_map,Function.comp_def] using congrArg (List.map Prod.fst) eq
    refine ⟨same,?_⟩
    intro i hit
    have mem : (i,f i) ∈ transcript g ys := eq ▸ List.mem_map.mpr ⟨i,hit,rfl⟩
    obtain ⟨j,_,e⟩ := List.mem_map.mp mem
    obtain ⟨rfl,reply⟩ := Prod.mk.inj e
    exact reply.symm
  · rintro ⟨rfl,agree⟩
    exact List.map_congr_left fun i h => by rw [agree i h]

theorem local_iff (present : D base) :
    Local D (Preserves base) ↔ ∃ xs, Basis D base xs := by
  constructor
  · rintro ⟨verify,valid⟩
    obtain ⟨xs,cert⟩ := (valid base present).mp (fun _ => rfl)
    refine ⟨xs,?_⟩
    intro f hf ok
    exact (valid f hf).mpr ⟨xs,by rw [transcript_iff.mpr ⟨rfl,ok⟩]; exact cert⟩
  · rintro ⟨xs,basis⟩
    refine ⟨(· = transcript base xs),?_⟩
    intro f hf
    constructor
    · intro good
      exact ⟨xs,transcript_iff.mpr ⟨rfl,fun i _ => good i⟩⟩
    · rintro ⟨ys,eq⟩
      obtain ⟨rfl,h⟩ := transcript_iff.mp eq
      exact basis f hf h

/-- One actual differing answer always witnesses loss of the contract. -/
theorem local_loss (D : (I → O) → Prop) (base : I → O) :
    Local D (fun f => ¬ Preserves base f) := by
  refine ⟨fun trace => ∃ i o, (i,o) ∈ trace ∧ o ≠ base i,?_⟩
  intro f _
  constructor
  · intro loss
    obtain ⟨i,ne⟩ := Classical.not_forall.mp loss
    exact ⟨[i],i,f i,List.mem_cons_self ..,ne⟩
  · rintro ⟨xs,i,o,mem,ne⟩ good
    obtain ⟨j,_,eq⟩ := List.mem_map.mp mem
    cases eq
    exact ne (good _)

/-! ## A family of total programs with binary results -/

inductive Program where
  | zero
  | single (index : Nat)
  deriving DecidableEq, Repr

def eval : Program → Nat → Bool
  | .zero, _ => false
  | .single n, i => decide (i = n)

def Family (f : Nat → Bool) := ∃ p, f = eval p

def Bounded (n : Nat) (f : Nat → Bool) :=
  f = eval .zero ∨ ∃ k < n, f = eval (.single k)

theorem syntax_check (p : Program) :
    Preserves (eval .zero) (eval p) ↔ p = .zero := by
  cases p with
  | zero => exact ⟨fun _ => rfl,fun _ _ => rfl⟩
  | single k =>
    constructor
    · intro h; have := h k; simp [eval] at this
    · intro eq; contradiction

theorem misses {k : Nat} {tests : List Nat} :
    Agree (eval (.single k)) (eval .zero) tests ↔ k ∉ tests := by
  constructor
  · intro same h; have := same k h; simp [eval] at this
  · intro miss i h
    have ne : i ≠ k := fun eq => miss (eq ▸ h)
    simp [eval,ne]

theorem untested (tests : List Nat) : ∃ k, k ∉ tests := by
  have bound : ∃ k, ∀ i ∈ tests, i < k := by
    induction tests with
    | nil => exact ⟨0,by simp⟩
    | cons i xs ih =>
      obtain ⟨k,h⟩ := ih
      refine ⟨max k (i+1),?_⟩
      intro j mem
      rcases List.mem_cons.mp mem with rfl | hit
      · omega
      · have := h j hit
        omega
  obtain ⟨k,h⟩ := bound
  exact ⟨k,fun hit => Nat.lt_irrefl k (h k hit)⟩

/-- Even a partial policy that happens to stop on the baseline returns
the identical label on a distinct program with a failing input. -/
theorem adaptive_collision {p : S → Move Nat Bool S Z} {queries : List Nat}
    (stop : Run p (eval .zero) s queries z) :
    ∃ k, k ∉ queries ∧ eval (.single k) k ≠ eval .zero k ∧
      transcript (eval (.single k)) queries = transcript (eval .zero) queries ∧
      Run p (eval (.single k)) s queries z := by
  obtain ⟨k,new⟩ := untested queries
  exact ⟨k,new,by simp [eval],transcript_iff.mpr ⟨rfl,misses.mpr new⟩,
    stop.replay (misses.mpr new)⟩

theorem no_basis (tests : List Nat) : ¬ Basis Family (eval .zero) tests := by
  intro basis
  obtain ⟨k,new⟩ := untested tests
  have good := basis _ ⟨.single k,rfl⟩ (misses.mpr new)
  exact Program.noConfusion ((syntax_check _).mp good)

theorem no_adaptive : ¬ Testable Family (eval .zero) := by
  intro solver
  obtain ⟨xs,sufficient⟩ := (testable_iff ⟨.zero,rfl⟩).mp solver
  exact no_basis xs sufficient

theorem no_local : ¬ Local Family (Preserves (eval .zero)) := by
  intro checker
  obtain ⟨xs,sufficient⟩ := (local_iff ⟨.zero,rfl⟩).mp checker
  exact no_basis xs sufficient

/-- A finite verdict exists. Even source inspection for this family is
decidable. Its two verdicts tell us nothing about which input fails. -/
def verdict (p : Program) := decide (p = .zero)

theorem verdict_exact (p : Program) :
    verdict p = true ↔ Preserves (eval .zero) (eval p) := by
  simp [verdict,syntax_check]

/-- Even a label assigned with unrestricted access to the program
cannot encode every per-input result if only finitely many labels are
available. The decoder can use both the label and the queried input. -/
theorem no_finite_profile (tags : List Z) (label : Program → Z)
    (finite : ∀ p, label p ∈ tags) (decode : Z → Nat → Bool) :
    ¬ ∀ p i, decode (label p) i = eval p i := by
  intro correct
  obtain ⟨tests,basis,_⟩ := finite_family (eval .zero) (tags.map decode)
  apply no_basis tests
  rintro f ⟨p,rfl⟩
  exact basis _ (List.mem_map.mpr ⟨label p,finite p,funext (correct p)⟩)

/-- A finite probe suite is complete for the bounded family precisely
when it includes all the potential failure sites. -/
theorem bounded_basis_iff (n : Nat) (tests : List Nat) :
    Basis (Bounded n) (eval .zero) tests ↔ ∀ i < n, i ∈ tests := by
  constructor
  · intro basis i lt
    by_cases hit : i ∈ tests
    · exact hit
    · have ok := basis _ (.inr ⟨i,lt,rfl⟩) (misses.mpr hit)
      exact Program.noConfusion ((syntax_check _).mp ok)
  · rintro all f (rfl | ⟨i,lt,rfl⟩) same
    · exact fun _ => rfl
    · exact (misses.mp same (all i lt)).elim

/-- Exactly n probes in the worst case, including n = 0. This lower
bound permits every adaptive policy and every choice of final labels. -/
theorem sharp (n budget : Nat) :
    Testable (Bounded n) (eval .zero) (· ≤ budget) ↔ n ≤ budget := by
  rw [budget_iff (show Bounded n (eval .zero) from .inl rfl)]
  constructor
  · rintro ⟨xs,basis,le⟩
    have total := (bounded_basis_iff n xs).mp basis
    have size := FiniteViews.cardinality (vs := List.range n) (ws := xs)
      (List.nodup_range _) (fun i hit => total i (List.mem_range.mp hit))
    rw [List.length_range] at size
    exact Nat.le_trans size le
  · intro le
    exact ⟨List.range n,(bounded_basis_iff ..).mpr (fun _ h => List.mem_range.mpr h),
      by simpa using le⟩

/-! ## Whole behavior classes across all baselines -/

def Separates (D : (I → O) → Prop) (xs : List I) :=
  ∀ f, D f → Basis D f xs

private theorem distinguish (fs : List (I → O)) : ∃ tests, Separates (· ∈ fs) tests := by
  induction fs with
  | nil => exact ⟨[],by intro f hit; contradiction⟩
  | cons f fs ih =>
    obtain ⟨xs,tail⟩ := ih
    obtain ⟨ys,head,_⟩ := finite_family f fs
    refine ⟨xs ++ ys,?_⟩
    intro g hg h hh eq
    rcases List.mem_cons.mp hg with rfl | mg <;> rcases List.mem_cons.mp hh with rfl | mh
    · exact fun _ => rfl
    · exact head h mh fun i hit => eq i (List.mem_append.mpr (.inr hit))
    · have e := head g mg fun i hit => (eq i (List.mem_append.mpr (.inr hit))).symm
      exact fun i => (e i).symm
    · exact tail _ mg _ mh fun i hit => eq i (List.mem_append.mpr (.inl hit))

private def vectors (alphabet : List O) : Nat → List (List O)
  | 0 => [[]]
  | n+1 => alphabet.flatMap fun y => (vectors alphabet n).map (List.cons y)

private theorem vector_count (alphabet : List O) (n : Nat) :
    (vectors alphabet n).length = alphabet.length ^ n := by
  have count (xs : List O) (vs : List (List O)) :
      (xs.flatMap fun y => vs.map (List.cons y)).length = vs.length * xs.length := by
    induction xs with
    | nil => simp
    | cons x xs ih => rw [List.flatMap_cons,List.length_append,List.length_map,ih,
        List.length_cons,Nat.mul_succ,Nat.add_comm]
  induction n with
  | zero => rfl
  | succ n ih => rw [vectors,count,ih,Nat.pow_succ]

/-- At most m^k behaviors when k tests distinguish every pair and
the answer alphabet has m elements. Choose realized representatives. -/
theorem cover (alphabet : List O) (answers : ∀ f, D f → ∀ i, f i ∈ alphabet)
    (sep : Separates D xs) :
    ∃ fs : List (I → O), fs.length ≤ alphabet.length ^ xs.length ∧
      (∀ f ∈ fs, D f) ∧ ∀ f, D f → f ∈ fs := by
  obtain ⟨fs,le,real,rep⟩ := FiniteViews.choose_views
    (fun f trace => xs.map f = trace) D (vectors alphabet xs.length)
  rw [vector_count] at le
  refine ⟨fs,le,real,?_⟩
  intro f hf
  have vector (ys : List I) : ys.map f ∈ vectors alphabet ys.length := by
    induction ys with
    | nil => exact List.mem_cons_self ..
    | cons i ys ih =>
      rw [List.length_cons,vectors]
      exact List.mem_flatMap.mpr ⟨_,answers f hf i,List.mem_map.mpr ⟨_,ih,rfl⟩⟩
  obtain ⟨g,member,equal⟩ := rep _ (vector xs) ⟨_,hf,rfl⟩
  have same := sep f hf g (real _ member) (List.map_inj_left.mp equal)
  exact funext same ▸ member

/-- Finitely many answers per test (with a common finite alphabet)
reduce to finitely many whole behaviors exactly when one finite suite
distinguishes every pair in the family. -/
theorem finite_iff (alphabet : List O) (answers : ∀ f, D f → ∀ i, f i ∈ alphabet) :
    (∃ fs : List (I → O), ∀ f, D f → f ∈ fs) ↔ ∃ xs, Separates D xs := by
  constructor
  · rintro ⟨fs,all⟩
    obtain ⟨xs,sep⟩ := distinguish fs
    exact ⟨xs,fun f hf g hg => sep f (all f hf) g (all g hg)⟩
  · rintro ⟨xs,sep⟩
    obtain ⟨fs,_,_,all⟩ := cover alphabet answers sep
    exact ⟨fs,all⟩

end AbiLean.CoverageLimit
