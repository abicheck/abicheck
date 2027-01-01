/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedSuite

/-!
# What can a compatibility checker conclude from its evidence?

R e w means the evidence e is consistent with world w. Neither direction
is assumed total or functional. A world can include deployment and schedule
choices, or an entire set of possible runs. P is the loss predicate for
the chosen contract. The theorems are relative to R and P. Establishing
that real executions are covered by R is a separate obligation.

The semantic optimum uses classical logic. The finite implementation
requires an exhaustive list of possibilities and a correct test on them.
-/
namespace AbiLean.CoverageEvidence

universe u v z
variable {E : Type u} {W : Type v} {F : Type z}
    {R : E → W → Prop} {P : W → Prop} {e : E}

def Supported (R : E → W → Prop) (e : E) := ∃ w, R e w
def May (R : E → W → Prop) (P : W → Prop) (e : E) := ∃ w, R e w ∧ P w
def Must (R : E → W → Prop) (P : W → Prop) (e : E) := ∀ w, R e w → P w

def Mixed (R : E → W → Prop) (P : W → Prop) (e : E) :=
  May R P e ∧ May R (fun w => ¬ P w) e

theorem bounds (live : Supported R e) (P : W → Prop) : Must R P e → May R P e := by
  obtain ⟨w,ok⟩ := live
  exact fun all => ⟨w,ok,all _ ok⟩

theorem dual : Must R (fun w => ¬ P w) e ↔ ¬ May R P e := by simp [May,Must]

theorem mixed_iff : Mixed R P e ↔ May R P e ∧ ¬ Must R P e := by
  classical
  simp [Mixed,May,Must]

/-- Every no-false-positive test is bounded above by must-loss.
Every no-false-negative test must include may-loss. -/
theorem lower (test : E → Prop) :
    (∀ e w, R e w → test e → P w) ↔ ∀ e, test e → Must R P e :=
  ⟨fun safe a pos w ok => safe a w ok pos,fun bound a w ok pos => bound a pos w ok⟩

theorem upper (test : E → Prop) :
    (∀ e w, R e w → P w → test e) ↔ ∀ e, May R P e → test e := by
  constructor
  · rintro safe a ⟨w,ok,loss⟩
    exact safe a w ok loss
  · exact fun bound a w ok loss => bound a ⟨w,ok,loss⟩

inductive Verdict where
  | loss
  | kept
  | unknown
  deriving DecidableEq, Repr

def Sound (R : E → W → Prop) (P : W → Prop) (e : E) : Verdict → Prop
  | .loss => Must R P e
  | .kept => Must R (fun w => ¬ P w) e
  | .unknown => True

/-- A definite answer refines abstention. Opposite definite answers
are incomparable. -/
def Below (a b : Verdict) : Prop := a = .unknown ∨ a = b

theorem Below.antisymm {a b : Verdict} (ab : Below a b) (ba : Below b a) : a = b := by
  rcases ab with rfl | same
  · exact (ba.elim id id).symm
  · exact same

/-- Empty evidence classes get no verdict. In particular, vacuous
universal quantification can never certify either loss or preservation. -/
noncomputable def optimum (R : E → W → Prop) (P : W → Prop) (e : E) : Option Verdict := by
  classical
  exact if Supported R e then
    some (if Must R P e then .loss else if May R P e then .unknown else .kept)
  else none

theorem unsupported_iff : optimum R P e = none ↔ ¬ Supported R e := by
  unfold optimum
  split <;> simp_all

theorem loss_iff : optimum R P e = some .loss ↔ Supported R e ∧ Must R P e := by
  by_cases h : Supported R e <;> by_cases m : Must R P e <;>
    by_cases p : May R P e <;> simp [optimum,h,m,p]

theorem kept_iff : optimum R P e = some .kept ↔
    Supported R e ∧ Must R (fun w => ¬ P w) e := by
  rw [dual]
  by_cases h : Supported R e
  · by_cases m : Must R P e
    · simp [optimum,h,m,bounds h P m]
    · by_cases p : May R P e <;> simp [optimum,h,m,p]
  · simp [optimum,h]

theorem unknown_iff : optimum R P e = some .unknown ↔ Mixed R P e := by
  rw [mixed_iff]
  by_cases p : May R P e
  · have live : Supported R e := ⟨p.choose,p.choose_spec.1⟩
    by_cases m : Must R P e <;> simp [optimum,live,m,p]
  · by_cases h : Supported R e <;> by_cases m : Must R P e <;> simp [optimum,h,m,p]

theorem forced (mixed : Mixed R P e) {a : Verdict} (safe : Sound R P e a) :
    a = .unknown := by
  cases a with
  | loss => exact ((mixed_iff.mp mixed).2 safe).elim
  | kept => exact (dual.mp safe mixed.1).elim
  | unknown => rfl

/-- This answer is the unique most informative sound answer on each
supported input, even compared with noncomputable rules. -/
theorem optimal_iff {a : Verdict} : optimum R P e = some a ↔
    Supported R e ∧ Sound R P e a ∧ ∀ b, Sound R P e b → Below b a := by
  have best (b : Verdict) (eq : optimum R P e = some b) :
      Supported R e ∧ Sound R P e b ∧ ∀ c, Sound R P e c → Below c b := by
    have live : Supported R e := Classical.byContradiction fun no => by
      rw [unsupported_iff.mpr no] at eq; cases eq
    refine ⟨live,?_,?_⟩
    · cases b
      · exact (loss_iff.mp eq).2
      · exact (kept_iff.mp eq).2
      · trivial
    · intro c sound
      cases b with
      | unknown => exact .inl (forced (unknown_iff.mp eq) sound)
      | loss =>
        cases c with
        | kept => exact (dual.mp sound (bounds live P (loss_iff.mp eq).2)).elim
        | loss => exact .inr rfl
        | unknown => exact .inl rfl
      | kept =>
        cases c with
        | loss => exact (dual.mp (kept_iff.mp eq).2 (bounds live P sound)).elim
        | kept => exact .inr rfl
        | unknown => exact .inl rfl
  refine ⟨best _,?_⟩
  rintro ⟨live,safe,dominates⟩
  cases eq : optimum R P e with
  | none => exact (unsupported_iff.mp eq live).elim
  | some b =>
    obtain ⟨_,sound,top⟩ := best b eq
    exact congrArg some (Below.antisymm (dominates _ sound) (top _ safe))

def Exact (R : E → W → Prop) (P : W → Prop) (f : E → Bool) :=
  ∀ e w, R e w → (f e = true ↔ P w)

def Invariant (R : E → W → Prop) (P : W → Prop) :=
  ∀ e x y, R e x → R e y → (P x ↔ P y)

theorem exact_iff : (∃ f, Exact R P f) ↔ Invariant R P := by
  constructor
  · rintro ⟨_,correct⟩ a x y hx hy
    exact (correct a x hx).symm.trans (correct a y hy)
  · classical
    intro stable
    refine ⟨fun a => decide (May R P a),fun a w ok => ?_⟩
    rw [decide_eq_true_eq]
    exact ⟨fun ⟨x,h,p⟩ => (stable a x w h ok).mp p,fun p => ⟨w,ok,p⟩⟩

theorem no_exact (mixed : Mixed R P e) : ¬ ∃ f, Exact R P f := by
  obtain ⟨⟨x,hx,px⟩,y,hy,py⟩ := mixed
  exact fun exactRule => py ((exact_iff.mp exactRule e x y hx hy).mp px)

/-- Supporting *every* possible contract on these worlds would require
recovering the world itself. A fixed contract only requires invariance. -/
theorem universal_iff :
    (∀ Q : W → Prop, ∃ f, Exact R Q f) ↔
      ∀ a x y, R a x → R a y → x = y := by
  constructor
  · intro every a x y hx hy
    exact (exact_iff.mp (every (fun w => x = w)) a x y hx hy).mp rfl
  · intro unique Q
    apply exact_iff.mpr
    intro a x y hx hy
    rw [unique a x y hx hy]

def augment (R : E → W → Prop) (measure : W → F) (v : E × F) (w : W) :=
  R v.1 w ∧ measure w = v.2

/-- An additional measurement suffices exactly when it separates every
still-confused loss/preservation pair. Distinguishing worlds on the same
side of the contract is unnecessary. -/
theorem repair_iff (measure : W → F) :
    (∃ f, Exact (augment R measure) P f) ↔
      ∀ a x y, R a x → R a y → P x → ¬ P y → measure x ≠ measure y := by
  rw [exact_iff]
  constructor
  · intro stable a x y hx hy loss kept eq
    exact kept ((stable (a,measure y) x y ⟨hx,eq⟩ ⟨hy,rfl⟩).mp loss)
  · rintro split ⟨a,m⟩ x y ⟨hx,ex⟩ ⟨hy,ey⟩
    exact ⟨fun px => Classical.byContradiction fun ny =>
        split a x y hx hy px ny (ex.trans ey.symm),
      fun py => Classical.byContradiction fun nx =>
        split a y x hy hx py nx (ey.trans ex.symm)⟩

/-- Extra observations can shrink the set of possible worlds. An
existing sound conclusion must survive on every supported refinement. -/
def Refines (fine : F → W → Prop) (coarse : E → W → Prop) (forget : F → E) :=
  ∀ f w, fine f w → coarse (forget f) w

theorem refines {fine : F → W → Prop} {forget : F → E} {f : F} {a b : Verdict}
    (sub : Refines fine R forget) (old : optimum R P (forget f) = some a)
    (new : optimum fine P f = some b) : Below a b := by
  apply (optimal_iff.mp new).2.2
  have h := (optimal_iff.mp old).2.1
  cases a with
  | unknown => trivial
  | loss | kept => exact fun w ok => h w (sub f w ok)

def finite (ws : List W) (test : W → Bool) : Option Verdict :=
  if ws.isEmpty then none else
  if ws.all test then some .loss else if ws.any test then some .unknown else some .kept

theorem finite_eq {ws : List W} {test : W → Bool}
    (cover : ∀ w, w ∈ ws ↔ R e w)
    (correct : ∀ w ∈ ws, test w = true ↔ P w) :
    finite ws test = optimum R P e := by
  have empty : ws.isEmpty = true ↔ ¬ Supported R e := by
    simp only [Supported,← cover]
    cases ws <;> simp
  have must : ws.all test = true ↔ Must R P e := by
    simp only [List.all_eq_true,Must,← cover]
    exact forall_congr' fun w => forall_congr' fun h => correct w h
  have may : ws.any test = true ↔ May R P e := by
    simp only [List.any_eq_true,May,← cover]
    exact exists_congr fun w => and_congr_right fun h => correct w h
  by_cases live : Supported R e <;> by_cases m : Must R P e <;> by_cases p : May R P e <;>
    simp [finite,empty,must,may,optimum,live,m,p]

namespace Timed
open TimedSession (Catalog Key)
open TimedLookup (Status)
open TimedSuite (Probe suite status number)

/-- Ten cold observations include the exact refusal when no word is
returned. The extra intervention writes unequal words before opening B. -/
abbrev Answer := Status × Option Nat
abbrev Cold := Key → Bool → Answer
abbrev Full := Cold × Answer

def answer (b : Catalog) (p : Probe) : Answer :=
  let s := status b p.key p.right
  (s,if s = .ready then some (number b p) else none)

def extra : Probe := ⟨.old,true,true⟩
def cold (b : Catalog) : Cold := fun k r => answer b ⟨k,r,false⟩
def full (b : Catalog) : Full := (cold b,answer b extra)
def Coarse (e : Cold) (b : Catalog) := cold b = e
def Fine (e : Full) (b : Catalog) := full b = e

theorem stronger : Refines Fine Coarse Prod.fst :=
  fun _ _ h => congrArg Prod.fst h

def Loss (a b : Catalog) := TimedSuite.all a b = false

/-- The executable rule sees only the replacement's evidence. The
baseline is fixed. A former refusal imposes no success obligation. -/
def detect (a : Catalog) (v : Full) : Bool :=
  !(suite.all fun p =>
    let seen := if p.write then v.2 else v.1 p.key p.right
    decide (status a p.key p.right = .ready → seen = (.ready,some (number a p))))

private theorem readout (b : Catalog) (p : Probe) (mem : p ∈ suite) :
    (if p.write then (full b).2 else (full b).1 p.key p.right) = answer b p := by
  by_cases mark : p.write = true
  · have fixed : p = extra := by
      simp [suite] at mem
      rcases mem with h|h|h|h|h|h|h|h|h|h|h <;> cases h <;> first | rfl | contradiction
    rw [fixed]
    rfl
  · obtain ⟨k,r,w⟩ := p
    cases w
    · rfl
    · contradiction

theorem exact_full (a : Catalog) : Exact Fine (Loss a) (detect a) := by
  rintro _ b (eq : full b = _)
  rw [← eq]
  have h : detect a (full b) = false ↔ TimedSuite.all a b = true := by
    have flag (x : Bool) : (!x) = false ↔ x = true := by cases x <;> decide
    simp only [detect,flag,TimedSuite.all,List.all_eq_true,
      TimedSuite.check,decide_eq_true_eq]
    refine forall_congr' fun p => forall_congr' fun mem => ?_
    rw [readout b p mem]
    by_cases ok : status b p.key p.right = .ready <;> simp [answer,ok]
  unfold Loss
  cases x : detect a (full b) <;> cases y : TimedSuite.all a b <;> simp_all

/-- Catalog-level collision. Only the layout of the writable provider
changes. Both initial words are 7, so observing all cold values hides
which one B will use after the intervention. -/
def sample (split : Bool) : Catalog := fun k =>
  if k = .old then ⟨.ready,.ready,if split then 12288 else 12284,7,7⟩
  else TimedContract.sample k

theorem collision : cold (sample false) = cold (sample true) := by
  funext k r
  cases k <;> cases r <;> decide +kernel

theorem separates :
    answer (sample false) extra = (.ready,some 6) ∧
    answer (sample true) extra = (.ready,some 27) ∧
    TimedSuite.all (sample true) (sample false) = false ∧
    TimedSuite.all (sample true) (sample true) = true := by
  decide +kernel

theorem ambiguous : Mixed Coarse (Loss (sample true)) (cold (sample true)) :=
  ⟨⟨_,collision,separates.2.2.1⟩,sample true,rfl,by simp [Loss,separates.2.2.2]⟩

theorem impossible : ¬ ∃ f, Exact Coarse (Loss (sample true)) f := no_exact ambiguous

theorem strict :
    optimum Coarse (Loss (sample true)) (cold (sample true)) = some .unknown ∧
    optimum Fine (Loss (sample true)) (full (sample false)) = some .loss ∧
    optimum Fine (Loss (sample true)) (full (sample true)) = some .kept := by
  have inv := exact_iff.mp ⟨_,exact_full (sample true)⟩
  refine ⟨unknown_iff.mpr ambiguous,loss_iff.mpr ⟨⟨sample false,rfl⟩,?_⟩,
    kept_iff.mpr ⟨⟨sample true,rfl⟩,?_⟩⟩
  · exact fun b h => (inv _ (sample false) b rfl h).mp separates.2.2.1
  · intro b h loss
    have bad := (inv _ b (sample true) h rfl).mp loss
    unfold Loss at bad
    rw [separates.2.2.2] at bad
    contradiction

/-- Transport to raw files is conditional on independently established
ELF summaries. The catalog example does not assert native acquisition. -/
theorem raw_iff {l r : GnuImage.Raw} {fs gs : TimedSession.Images} {a b : Catalog}
    (old : TimedContract.Summarizes l r fs a) (new : TimedContract.Summarizes l r gs b) :
    detect a (full b) = true ↔ ¬ TimedSuite.Preserves l r fs gs := by
  rw [exact_full a _ b rfl,← TimedSuite.complete_iff old new,Loss]
  cases TimedSuite.all a b <;> decide

end Timed

end AbiLean.CoverageEvidence
