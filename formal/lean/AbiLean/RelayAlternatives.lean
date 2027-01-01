/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayCover
import AbiLean.RelayContract

/-!
# Nondeterministic deployment of whole relay catalogs

Each choice supplies one catalog for the entire execution. Refinement
permits dropping old alternatives. Every new choice must bind, and each
new operational outcome must have one matching old execution. Divergence
after a first return retains the value observed at that return.
-/
namespace AbiLean.RelayAlternatives
open GnuImage (Raw)
open RelayFiles
open RelayContract (Cause catalog Bindable)
open FiniteViews (Views)

abbrev Choices := List File → Prop
abbrev Supported (raw : Raw) (xs : Choices) := ∀ fs, xs fs → Domain raw fs

def May (raw : Raw) (xs : Choices) (r : RelayCalls.Result) : Prop :=
  Views (Seen raw) xs (.ran r)

/-- A first word remains observable if the second call loops. -/
def First (raw : Raw) (xs : Choices) (x : Nat) : Prop :=
  May raw xs (.cycleSecond x) ∨ ∃ y, May raw xs (.returned x y)

def Allowed (raw : Raw) (old : Choices) : Event → Prop
  | .rejected _ => False
  | .ran r => May raw old r

def Refines (raw : Raw) (old new : Choices) : Prop :=
  ∀ e, Views (Seen raw) new e → Allowed raw old e

/-- The first prefix which no old choice can supply. A failure at the
second site requires evidence of a matching first word in the old family. -/
inductive Loss (raw : Raw) (old new : Choices) : Cause → Prop where
  | binding {fs i k} (choice : new fs) (input : Inputs raw fs i)
      (failed : RelayLink.Failure i.world k) : Loss raw old new (.binding k)
  | firstCycle (run : May raw new .cycleFirst) (novel : ¬ May raw old .cycleFirst) :
      Loss raw old new (.call .firstCycle)
  | firstValue {x} (run : First raw new x) (novel : ¬ First raw old x) :
      Loss raw old new (.call .firstValue)
  | secondCycle {x} (run : May raw new (.cycleSecond x)) (prior : First raw old x)
      (novel : ¬ May raw old (.cycleSecond x)) : Loss raw old new (.call .secondCycle)
  | secondValue {x y} (run : May raw new (.returned x y)) (prior : First raw old x)
      (novel : ¬ May raw old (.returned x y)) : Loss raw old new (.call .secondValue)

variable {raw : Raw} {old new : Choices} {k : Cause} {x y : Nat}

/-- On supported choices this is precisely successful binding for every
replacement together with inclusion of the possible operational outcomes. -/
theorem refines_iff (valid : Supported raw new) :
    Refines raw old new ↔
      (∀ fs, new fs → Bindable raw fs) ∧ ∀ r, May raw new r → May raw old r := by
  constructor
  · intro ok
    refine ⟨?_,fun r seen => ok (.ran r) seen⟩
    intro fs choice
    obtain ⟨e,seen⟩ := all_inputs.mp (valid fs choice)
    have allowed := ok e ⟨fs,choice,seen⟩
    cases seen with
    | rejected => contradiction
    | ran input bound _ _ => exact ⟨_,input,bound.1⟩
  · rintro ⟨bound,subset⟩ e ⟨fs,choice,seen⟩
    cases e with
    | ran r => exact subset r ⟨fs,choice,seen⟩
    | rejected k =>
      obtain ⟨i,hi,ok⟩ := bound fs choice
      cases seen with
      | rejected input bad =>
        cases Option.some.inj ((parseApp_iff.mpr hi).symm.trans (parseApp_iff.mpr input))
        obtain ⟨_,ready⟩ := (RelayLink.binding_iff hi.2.2.2.1).mp ok
        have fail := (RelayLink.failure_iff hi.2.2.2.1).mp bad
        rw [ready] at fail
        cases fail

theorem excludes (bad : Loss raw old new k) : ¬ Refines raw old new := by
  intro ok
  cases bad with
  | binding choice input failed => exact ok _ ⟨_,choice,.rejected input failed⟩
  | firstCycle run novel => exact novel (ok _ run)
  | firstValue run novel =>
    rcases run with loop | ⟨y,pair⟩
    · exact novel (.inl (ok _ loop))
    · exact novel (.inr ⟨y,ok _ pair⟩)
  | secondCycle run _ novel => exact novel (ok _ run)
  | secondValue run _ novel => exact novel (ok _ run)

/-- Different deployments can have different first discrepancies. -/
theorem complete : ¬ Refines raw old new ↔ ∃ k ∈ catalog, Loss raw old new k := by
  constructor
  · intro bad
    obtain ⟨e,h⟩ := Classical.not_forall.mp bad
    obtain ⟨seen,novel⟩ := Classical.not_imp.mp h
    cases e with
    | rejected k =>
      obtain ⟨fs,choice,seen⟩ := seen
      cases seen with
      | rejected input failed =>
        exact ⟨.binding k,by cases failed <;> decide,.binding choice input failed⟩
    | ran r =>
      cases r with
      | cycleFirst => exact ⟨.call .firstCycle,by decide,.firstCycle seen novel⟩
      | cycleSecond x =>
        by_cases prior : First raw old x
        · exact ⟨.call .secondCycle,by decide,.secondCycle seen prior novel⟩
        · exact ⟨.call .firstValue,by decide,.firstValue (x := x) (.inl seen) prior⟩
      | returned x y =>
        by_cases prior : First raw old x
        · exact ⟨.call .secondValue,by decide,.secondValue seen prior novel⟩
        · exact ⟨.call .firstValue,by decide,.firstValue (x := x) (.inr ⟨y,seen⟩) prior⟩
  · rintro ⟨_,_,loss⟩
    exact excludes loss

/-- A catalog that cannot be inspected invalidates the entire finite
comparison. It cannot silently disappear from the family. -/
def reports (raw : Raw) (ss : List (List File)) : Option (List Event) :=
  ss.mapM (fun fs => (inspect raw fs).map event)

variable {ss ts : List (List File)} {es : List Event}

private theorem cons_iff {fs} :
    reports raw (fs::ss) = some es ↔
    ∃ q rest, inspect raw fs = some q ∧ reports raw ss = some rest ∧ es = event q :: rest := by
  simp [reports,List.mapM_cons,bind,Option.bind_eq_some,pure]
  constructor
  · rintro ⟨_,⟨q,h,rfl⟩,rest,t,rfl⟩
    exact ⟨q,h,rest,t,rfl⟩
  · rintro ⟨q,h,rest,t,rfl⟩
    exact ⟨_,⟨q,h,rfl⟩,rest,t,rfl⟩

theorem reports_domain : (∃ es, reports raw ss = some es) ↔ Supported raw (· ∈ ss) := by
  induction ss with
  | nil => exact ⟨(fun _ _ h => by cases h),fun _ => ⟨[],rfl⟩⟩
  | cons fs ss ih =>
    constructor
    · rintro ⟨_,ok⟩
      obtain ⟨q,es,hit,rest,_⟩ := cons_iff.mp ok
      intro s mem
      rcases List.mem_cons.mp mem with rfl | tail
      · exact domain_iff.mpr ⟨q,hit⟩
      · exact ih.mp ⟨es,rest⟩ s tail
    · intro all
      obtain ⟨q,hit⟩ := domain_iff.mp (all fs (by simp))
      obtain ⟨es,rest⟩ := ih.mpr (fun s mem => all s (List.mem_cons_of_mem _ mem))
      exact ⟨_,cons_iff.mpr ⟨q,es,hit,rest,rfl⟩⟩

theorem reports_mem (ok : reports raw ss = some es) (e : Event) :
    e ∈ es ↔ Views (Seen raw) (· ∈ ss) e := by
  induction ss generalizing es with
  | nil => cases ok; simp [Views]
  | cons fs ss ih =>
    obtain ⟨q,rest,hit,tail,rfl⟩ := cons_iff.mp ok
    rw [List.mem_cons,ih tail]
    constructor
    · rintro (rfl | ⟨s,mem,seen⟩)
      · exact ⟨fs,by simp,observe hit⟩
      · exact ⟨s,List.mem_cons_of_mem _ mem,seen⟩
    · rintro ⟨s,mem,seen⟩
      rcases List.mem_cons.mp mem with rfl | later
      · exact Or.inl ((seen_iff hit).mp seen).symm
      · exact Or.inr ⟨s,later,seen⟩

def accept (prior : List Event) : Event → Bool
  | .rejected _ => false
  | .ran r => prior.contains (.ran r)

def compare (raw : Raw) (left right : List (List File)) : Option Bool := do
  let before ← reports raw left
  let after ← reports raw right
  return after.all (accept before)

theorem accept_iff (ok : reports raw ss = some es) (e : Event) :
    accept es e = true ↔ Allowed raw (· ∈ ss) e := by
  cases e <;> simp [accept,Allowed,May,reports_mem ok]

theorem compare_domain : (∃ b, compare raw ss ts = some b) ↔
    Supported raw (· ∈ ss) ∧ Supported raw (· ∈ ts) := by
  rw [← reports_domain,← reports_domain]
  cases a : reports raw ss <;> cases b : reports raw ts <;> simp [compare,a,b]

theorem compare_correct {b} (ok : compare raw ss ts = some b) :
    b = true ↔ Refines raw (· ∈ ss) (· ∈ ts) := by
  obtain ⟨es,left,h⟩ := Option.bind_eq_some.mp ok
  obtain ⟨xs,right,h⟩ := Option.bind_eq_some.mp h
  cases h
  simp only [Refines,List.all_eq_true,reports_mem right,accept_iff left]

/-- Representatives are existing choices. Their existence does not
require or imply an algorithm for enumerating an arbitrary family. -/
theorem small_comparison (left : Supported raw old) (right : Supported raw new) :
    ∃ ss ts b, ss.length ≤ 34 ∧ ts.length ≤ 34 ∧
      (∀ s ∈ ss, old s) ∧ (∀ s ∈ ts, new s) ∧
      compare raw ss ts = some b ∧ (b = true ↔ Refines raw old new) := by
  obtain ⟨ss,ns,sub,eq⟩ := representatives raw old
  obtain ⟨ts,nt,sub',eq'⟩ := representatives raw new
  obtain ⟨b,ok⟩ := compare_domain.mpr
    ⟨fun s mem => left s (sub s mem).1,fun s mem => right s (sub' s mem).1⟩
  refine ⟨ss,ts,b,ns,nt,fun s mem => (sub s mem).1,fun s mem => (sub' s mem).1,ok,?_⟩
  have h : ∀ e, Allowed raw old e ↔ Allowed raw (· ∈ ss) e := by
    intro e
    cases e <;> simp [Allowed,May,eq]
  rw [compare_correct ok]
  simp only [Refines,h,eq']

private theorem same {a : List File} {e f : Event} (h : Seen raw a e) (g : Seen raw a f) :
    e = f := by
  obtain ⟨_,ok⟩ := domain_iff.mp (all_inputs.mpr ⟨_,h⟩)
  exact ((seen_iff ok).mp h).symm.trans ((seen_iff ok).mp g)

/-- With one old deployment the alternatives contract reduces to preserving
its operational result, including an unchanged divergent result. -/
theorem fixed {a b : List File} {r : RelayCalls.Result}
    (prior : Seen raw a (.ran r)) (valid : Domain raw b) :
    Refines raw (· ∈ [a]) (· ∈ [b]) ↔ Seen raw b (.ran r) := by
  constructor
  · intro ok
    obtain ⟨e,seen⟩ := all_inputs.mp valid
    have allowed := ok e ⟨b,by simp,seen⟩
    cases e with
    | rejected => contradiction
    | ran t =>
      obtain ⟨s,mem,oldRun⟩ := allowed
      cases List.mem_singleton.mp mem
      rw [same prior oldRun]
      exact seen
  · rintro kept e ⟨s,mem,seen⟩
    cases List.mem_singleton.mp mem
    rw [same seen kept]
    exact ⟨_,by simp,prior⟩

/-- A first return x in one old choice and a second-site loop after z in
another do not license a new loop after x. The saved first word matters. -/
theorem cycle_recombination {a b c : List File} {z : Nat}
    (pair : Seen raw a (.ran (.returned x y))) (loop : Seen raw b (.ran (.cycleSecond z)))
    (mixed : Seen raw c (.ran (.cycleSecond x))) (diff : x ≠ z) :
    First raw (· ∈ [a,b]) x ∧ May raw (· ∈ [a,b]) (.cycleSecond z) ∧
    Loss raw (· ∈ [a,b]) (· ∈ [c]) (.call .secondCycle) ∧
    ¬ Refines raw (· ∈ [a,b]) (· ∈ [c]) := by
  have first : First raw (· ∈ [a,b]) x := .inr ⟨y,a,by simp,pair⟩
  have novel : ¬ May raw (· ∈ [a,b]) (.cycleSecond x) := by
    rintro ⟨s,mem,seen⟩
    rcases List.mem_cons.mp mem with rfl | tail
    · cases same pair seen
    · cases List.mem_singleton.mp tail
      exact diff (RelayCalls.Result.cycleSecond.inj (Event.ran.inj (same seen loop)))
  have run : May raw (· ∈ [c]) (.cycleSecond x) := ⟨c,by simp,mixed⟩
  have loss := Loss.secondCycle run first novel
  exact ⟨first,⟨b,by simp,loop⟩,loss,excludes loss⟩

end AbiLean.RelayAlternatives
