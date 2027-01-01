/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RecordTree
import AbiLean.RecordBounds
import AbiLean.RecordContexts

/-!
# Exact distinguishing budgets for type-correct record initializers

Fix a declaration environment and an object type. Only the positional
initializer varies between tests. The common suite distinguishes all
positions in this type using either an aligned word or its low byte.
An object-size bound limits the number of tests uniformly across types.
Each type may use a different suite. These are mathematical witnesses,
with no requirement that a compiler or machine can materialize them.
-/
namespace AbiLean.RecordFamily
open HeaderSyntax HeaderElab RecordOffset RecordLayout
open SourceProjection (Value)
open RecordContexts (Row Observe full status)
open RecordBounds (ptrdiffMax)

variable {ds : List Record} {ty : Ty} {n k : Nat} {r : Row} {obs : Observe}

private theorem zeros_append (a b : Nat) :
    List.replicate a (0 : Int) ++ List.replicate b 0 = List.replicate (a+b) 0 := by
  induction a with
  | zero => simp
  | succ a ih => rw [Nat.succ_add,List.replicate_succ,List.replicate_succ 0 (a+b),
      List.cons_append,ih]

/-- No existing initialized object is required to build the first one. -/
theorem zero (w : Width ds ty n) :
    ∃ z v, Initializes ds ty z v ∧ words v = List.replicate n 0 := by
  refine Width.rec
    (motive_1 := fun t n _ => ∃ z v, Initializes ds t z v ∧ words v = List.replicate n 0)
    (motive_2 := fun fs n _ => ∃ zs e, Members ds fs zs e ∧ fields e = List.replicate n 0)
    ?_ ?_ ?_ ?_ w
  · exact ⟨_,_,.scalar (n := 0) (by decide),rfl⟩
  · rintro d _ _ dec rfl _ ⟨zs,e,a,eq⟩
    exact ⟨_,_,.record dec a,eq⟩
  · exact ⟨_,_,.nil,rfl⟩
  · rintro t name fs n m _ _ ⟨z,v,first,h⟩ ⟨zs,e,rest,tail⟩
    exact ⟨_,_,.cons first rest,by rw [fields,h,tail,zeros_append]⟩

def Admitted (ds : List Record) (ty : Ty) (r : Row) : Prop :=
  ∃ z v, Initializes ds ty z v ∧ words v = r

theorem realize (w : Width ds ty n) (ok : RecordContexts.Valid n r) : Admitted ds ty r := by
  obtain ⟨_,_,init,eq⟩ := zero w
  exact RecordTree.realize init r ok.2 (by rw [eq,List.length_replicate,ok.1])

theorem admitted_iff (defs : Definitions ds) (w : Width ds ty n) :
    Admitted ds ty r ↔ RecordContexts.Valid n r := by
  constructor
  · rintro ⟨_,_,init,rfl⟩
    exact ⟨(width init).unique defs w,RecordTree.valid init⟩
  · exact realize w

theorem executable_iff (defs : Definitions ds) (w : Width ds ty n) :
    (∃ z v, initValue ds ty z = some v ∧ words v = r) ↔ RecordContexts.Valid n r := by
  simp only [init_iff defs.1]
  exact admitted_iff defs w

abbrev Test := Init × Value

def flatten (test : Test) := words test.2

def Budget (ds : List Record) (ty : Ty) (n : Nat) (obs : Observe) (k : Nat) : Prop :=
  ∃ tests : List Test, tests.length ≤ k ∧ (∀ t ∈ tests, Initializes ds ty t.1 t.2) ∧
    ∀ i < n, ∀ j < n, (∀ t ∈ tests, obs i (flatten t) = obs j (flatten t)) → i = j

/-- Realize a suite in the given order, keeping repetitions. -/
theorem suite (w : Width ds ty n) {rs : List Row}
    (ok : ∀ r ∈ rs, RecordContexts.Valid n r) :
    ∃ tests : List Test, (∀ t ∈ tests, Initializes ds ty t.1 t.2) ∧ tests.map flatten = rs := by
  induction rs with
  | nil => exact ⟨[],by simp,rfl⟩
  | cons r rs ih =>
    obtain ⟨z,v,h,eq⟩ := realize w (ok r (List.mem_cons_self ..))
    obtain ⟨ts,valid,rest⟩ := ih fun r m => ok r (List.mem_cons_of_mem _ m)
    refine ⟨(z,v) :: ts,?_,by rw [List.map_cons,rest,show flatten (z,v) = r from eq]⟩
    intro t hit
    rcases List.mem_cons.mp hit with rfl | m
    · exact h
    · exact valid t m

theorem budget_iff (defs : Definitions ds) (w : Width ds ty n) :
    Budget ds ty n obs k ↔ RecordContexts.Budget n obs k := by
  constructor
  · rintro ⟨ts,le,ok,sep⟩
    refine ⟨ts.map flatten,by simpa using le,?_,?_⟩
    · intro r hit
      obtain ⟨t,m,rfl⟩ := List.mem_map.mp hit
      exact (admitted_iff defs w).mp ⟨_,_,ok t m,rfl⟩
    · intro i hi j hj eq
      exact sep i hi j hj fun t m => eq _ (List.mem_map_of_mem flatten m)
  · rintro ⟨rs,le,ok,sep⟩
    obtain ⟨ts,valid,rfl⟩ := suite w ok
    refine ⟨ts,by simpa using le,valid,?_⟩
    intro i hi j hj eq
    apply sep i hi j hj
    intro r hit
    obtain ⟨t,m,rfl⟩ := List.mem_map.mp hit
    exact eq t m

theorem full_iff (defs : Definitions ds) (w : Width ds ty n) (k : Nat) :
    Budget ds ty n full k ↔ n ≤ (2^31)^k :=
  (budget_iff defs w).trans (RecordContexts.full_iff n k)

theorem status_iff (defs : Definitions ds) (w : Width ds ty n) (k : Nat) :
    Budget ds ty n status k ↔ n ≤ 256^k :=
  (budget_iff defs w).trans (RecordContexts.status_iff n k)

theorem bounded (defs : Definitions ds) (w : Width ds ty n) (bound : 4*n ≤ ptrdiffMax) :
    Budget ds ty n full 2 ∧ Budget ds ty n status 8 := by
  rw [full_iff defs w,status_iff defs w]
  unfold ptrdiffMax at bound
  omega

theorem sharp (defs : Definitions ds) (w : Width ds ty (2^60)) :
    (Budget ds ty (2^60) full k ↔ 2 ≤ k) ∧ (Budget ds ty (2^60) status k ↔ 8 ≤ k) := by
  rw [full_iff defs w,status_iff defs w]
  constructor
  · constructor
    · intro cap
      apply Nat.le_of_not_lt
      intro small
      have := Nat.pow_le_pow_right (show 0 < 2^31 by decide) (show k ≤ 1 by omega)
      omega
    · exact fun le => Nat.le_trans (show 2^60 ≤ (2^31)^2 by decide)
        (Nat.pow_le_pow_right (by decide) le)
  · constructor
    · intro cap
      apply Nat.le_of_not_lt
      intro small
      have := Nat.pow_le_pow_right (show 0 < 256 by decide) (show k ≤ 7 by omega)
      omega
    · exact fun le => Nat.le_trans (show 2^60 ≤ 256^8 by decide)
        (Nat.pow_le_pow_right (by decide) le)

/-- Any positive width occurs in the declaration model. This auxiliary
type uses one distinct field name per word and need not be emitted. -/
private def flat (n : Nat) : Record :=
  ⟨"Flat",(List.range n).map fun i => (.scalar,String.mk (List.replicate (i+1) 'x'))⟩

private theorem flat_ok (pos : 0 < n) : RecordOK [] (flat n) := by
  refine ⟨?_,?_,?_⟩
  · intro eq
    have len := congrArg List.length eq
    simp [flat] at len
    omega
  · unfold flat
    apply List.pairwise_iff_getElem.mpr
    intro i j hi hj lt
    simp only [List.getElem_map,List.getElem_range]
    intro eq
    have := congrArg String.length eq
    simp only [String.length_mk,List.length_replicate] at this
    omega
  · intro f hit
    obtain ⟨_,_,rfl⟩ := List.mem_map.mp hit
    trivial

theorem declaration (pos : 0 < n) :
    ∃ ds ty, Definitions ds ∧ Width ds ty n ∧ RecordBounds.Fits ds (4*n) := by
  have defs : Definitions [flat n] := by
    refine ⟨by simp,?_⟩
    intro pre d post eq
    have len := congrArg List.length eq
    simp only [List.length_append,List.length_cons,List.length_nil] at len
    have : pre = [] := by simpa using (show pre.length = 0 by omega)
    subst pre
    cases eq
    exact flat_ok pos
  have span (is : List Nat) :
      Span [flat n] (is.map fun i => (.scalar,String.mk (List.replicate (i+1) 'x'))) is.length := by
    induction is with
    | nil => exact .nil
    | cons i is ih =>
      rw [List.length_cons,Nat.add_comm]
      exact .cons .scalar ih
  have w : Width [flat n] (.tag "Flat") n := by
    refine .record (d := flat n) (List.mem_cons_self ..) rfl ?_
    simpa [flat] using span (List.range n)
  refine ⟨_,_,defs,w,?_⟩
  intro d hit
  obtain rfl := List.mem_singleton.mp hit
  exact ⟨_,w,Nat.le_refl _⟩

/-- A single budget, with the suite chosen separately for each type. -/
def Uniform (obs : Observe) (k : Nat) : Prop :=
  ∀ {ds ty n}, Definitions ds → Width ds ty n → 4*n ≤ ptrdiffMax → Budget ds ty n obs k

theorem uniform_full_iff (k : Nat) : Uniform full k ↔ 2 ≤ k := by
  constructor
  · intro all
    obtain ⟨_,_,defs,w,_⟩ := declaration (show 0 < 2^60 by decide)
    exact (sharp defs w).1.mp (all defs w (by decide))
  · intro le ds ty n defs w bound
    obtain ⟨ts,ok,typed,sep⟩ := (bounded defs w bound).1
    exact ⟨ts,Nat.le_trans ok le,typed,sep⟩

theorem uniform_status_iff (k : Nat) : Uniform status k ↔ 8 ≤ k := by
  constructor
  · intro all
    obtain ⟨_,_,defs,w,_⟩ := declaration (show 0 < 2^60 by decide)
    exact (sharp defs w).2.mp (all defs w (by decide))
  · intro le ds ty n defs w bound
    obtain ⟨ts,ok,typed,sep⟩ := (bounded defs w bound).2
    exact ⟨ts,Nat.le_trans ok le,typed,sep⟩

/-- Requiring *all* declared types, including unused ones, to pass the
size guard leaves the uniform budget unchanged. For the converse, use
a single record of the same width and transfer its suite by flattening. -/
theorem checked_iff :
    (∀ {ds ty n}, RecordBounds.check ds ptrdiffMax = true → Width ds ty n →
      Budget ds ty n obs k) ↔ Uniform obs k := by
  constructor
  · intro all ds ty n defs w bound
    have known : Known ds ty := by
      cases w with
      | scalar => trivial
      | record dec hit _ => exact List.mem_map.mpr ⟨_,dec,hit⟩
    have pos := (RecordBounds.total defs known).2
    rw [RecordBounds.width_eq defs w] at pos
    obtain ⟨d,t,ok,sz,fit⟩ := declaration pos
    have chk : RecordBounds.check d ptrdiffMax = true := by
      apply (RecordBounds.check_iff ok).mpr
      intro g hit
      obtain ⟨i,wg,le⟩ := fit g hit
      exact ⟨i,wg,Nat.le_trans le bound⟩
    exact (budget_iff defs w).mpr ((budget_iff ok sz).mp (all chk sz))
  · intro all ds ty n chk w
    obtain ⟨defs,fit⟩ := RecordBounds.admitted_iff.mp chk
    exact all defs w (fit.bound defs (by decide) w)

end AbiLean.RecordFamily
