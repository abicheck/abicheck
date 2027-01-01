/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededCover

/-!
# Nondeterministic choice of a deployment

A choice supplies a whole catalog for both calls. Replacing each call by
an independent choice would introduce spurious pairs. Refinement here is
a safety property. The new deployment may drop alternatives, but every new
choice must bind and reproduce an ordered pair from a single old run.
-/
namespace AbiLean.NeededAlternatives
open GnuImage (Raw)
open NeededFiles
open FiniteViews (Views)

abbrev Choices := List File → Prop
abbrev Supported (raw : Raw) (xs : Choices) := ∀ fs, xs fs → Domain raw fs

def Pair (raw : Raw) (xs : Choices) (x y : Nat) : Prop :=
  ∃ s, Views (Seen raw) xs (.returned x y s)

def Allowed (raw : Raw) (old : Choices) : Event → Prop
  | .rejected _ => False
  | .returned x y _ => Pair raw old x y

def Refines (raw : Raw) (old new : Choices) : Prop :=
  ∀ e, Views (Seen raw) new e → Allowed raw old e

inductive Loss (raw : Raw) (old new : Choices) : Cause → Prop
  | binding {fs i k} (choice : new fs) (input : Inputs raw fs i)
      (failed : NeededLink.Failure i.client i.catalog k) : Loss raw old new (.binding k)
  | first {x y} (run : Pair raw new x y) (novel : ∀ z, ¬ Pair raw old x z) :
      Loss raw old new .first
  | second {x y} (run : Pair raw new x y) (prior : ∃ z, Pair raw old x z)
      (novel : ¬ Pair raw old x y) : Loss raw old new .second

variable {raw : Raw} {old new : Choices} {k : Cause}

theorem excludes (bad : Loss raw old new k) : ¬ Refines raw old new := by
  intro ok
  cases bad with
  | binding member input failure =>
    exact ok _ ⟨_,member,.rejected input failure⟩
  | first run novel =>
    obtain ⟨_,seen⟩ := run
    exact novel _ (ok _ seen)
  | second run _ novel =>
    obtain ⟨_,seen⟩ := run
    exact novel (ok _ seen)

/-- Distinct deployments can exhibit distinct first discrepancies. This
theorem needs no uniqueness assumption for the family as a whole. -/
theorem complete :
    ¬ Refines raw old new ↔ ∃ k ∈ catalog, Loss raw old new k := by
  constructor
  · intro bad
    obtain ⟨e,h⟩ := Classical.not_forall.mp bad
    obtain ⟨seen,novel⟩ := Classical.not_imp.mp h
    cases e with
    | rejected k =>
      obtain ⟨fs,choice,seen⟩ := seen
      cases seen with
      | rejected input failed =>
        refine ⟨.binding k,?_,.binding choice input failed⟩
        cases failed <;> decide
    | returned x y s =>
      have run : Pair raw new x y := ⟨s,seen⟩
      by_cases prior : ∃ z, Pair raw old x z
      · exact ⟨.second,by decide,.second run prior novel⟩
      · exact ⟨.first,by decide,.first run (fun z hz => prior ⟨z,hz⟩)⟩
  · rintro ⟨_,_,loss⟩
    exact excludes loss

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

def samePair (x y : Nat) : Event → Prop
  | .rejected _ => False
  | .returned u v _ => u = x ∧ v = y

instance (x y : Nat) : DecidablePred (samePair x y) := by
  intro e
  cases e <;> simp only [samePair] <;> infer_instance

def accept (prior : List Event) : Event → Prop
  | .rejected _ => False
  | .returned x y _ => ∃ e ∈ prior, samePair x y e

instance (prior : List Event) : DecidablePred (accept prior) := by
  intro e
  cases e <;> simp only [accept] <;> infer_instance

def compare (raw : Raw) (left right : List (List File)) : Option Bool := do
  let before ← reports raw left
  let after ← reports raw right
  return after.all (fun e => decide (accept before e))

theorem accept_iff (ok : reports raw ss = some es) (e : Event) :
    accept es e ↔ Allowed raw (· ∈ ss) e := by
  cases e with
  | rejected _ => rfl
  | returned x y _ =>
    constructor
    · rintro ⟨t,mem,eq⟩
      cases t with
      | rejected _ => contradiction
      | returned u v s =>
        obtain ⟨rfl,rfl⟩ := eq
        exact ⟨s,(reports_mem ok _).mp mem⟩
    · rintro ⟨s,run⟩
      exact ⟨.returned x y s,(reports_mem ok _).mpr run,rfl,rfl⟩

theorem compare_domain : (∃ b, compare raw ss ts = some b) ↔
    Supported raw (· ∈ ss) ∧ Supported raw (· ∈ ts) := by
  rw [← reports_domain,← reports_domain]
  cases a : reports raw ss <;> cases b : reports raw ts <;> simp [compare,a,b]

theorem compare_correct {b} (ok : compare raw ss ts = some b) :
    b = true ↔ Refines raw (· ∈ ss) (· ∈ ts) := by
  obtain ⟨es,left,h⟩ := Option.bind_eq_some.mp ok
  obtain ⟨xs,right,h⟩ := Option.bind_eq_some.mp h
  cases h
  simp only [Refines,List.all_eq_true,decide_eq_true_eq,reports_mem right,accept_iff left]

/-- Exact finite comparison for arbitrary supported deployment sets.
No effective enumeration of the sets themselves is assumed. -/
theorem small_comparison (left : Supported raw old) (right : Supported raw new) :
    ∃ ss ts b, ss.length ≤ 28 ∧ ts.length ≤ 28 ∧
      (∀ s ∈ ss, old s) ∧ (∀ s ∈ ts, new s) ∧
      compare raw ss ts = some b ∧ (b = true ↔ Refines raw old new) := by
  obtain ⟨ss,ns,sub,eq⟩ := representatives left
  obtain ⟨ts,nt,sub',eq'⟩ := representatives right
  obtain ⟨b,ok⟩ := compare_domain.mpr
    ⟨fun s mem => left s (sub s mem),fun s mem => right s (sub' s mem)⟩
  refine ⟨ss,ts,b,ns,nt,sub,sub',ok,?_⟩
  have h : ∀ e, Allowed raw old e ↔ Allowed raw (· ∈ ss) e := by
    intro e
    cases e <;> simp [Allowed,Pair,eq]
  rw [compare_correct ok]
  simp only [Refines,h,eq']

/-- Two old catalogs return (x,x) and (y,y). Both component values of
(x,y) are individually old. The first unsupported prefix ends at call two. -/
theorem recombination {a b c : List File} {x y s t u : Nat}
    (ha : Domain raw a) (hb : Domain raw b)
    (aa : Seen raw a (.returned x x s)) (bb : Seen raw b (.returned y y t))
    (ab : Seen raw c (.returned x y u)) (diff : x ≠ y) :
    Pair raw (· ∈ [a,b]) x x ∧ Pair raw (· ∈ [a,b]) y y ∧
    Pair raw (· ∈ [c]) x y ∧ Loss raw (· ∈ [a,b]) (· ∈ [c]) .second ∧
    ¬ Refines raw (· ∈ [a,b]) (· ∈ [c]) := by
  have oldA : Pair raw (· ∈ [a,b]) x x := ⟨s,a,by simp,aa⟩
  have oldB : Pair raw (· ∈ [a,b]) y y := ⟨t,b,by simp,bb⟩
  have mixed : Pair raw (· ∈ [c]) x y := ⟨u,c,by simp,ab⟩
  have novel : ¬ Pair raw (· ∈ [a,b]) x y := by
    rintro ⟨_,d,mem,seen⟩
    simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl
    · obtain ⟨_,ok⟩ := domain_iff.mp ha
      have eq := ((seen_iff ok).mp aa).symm.trans ((seen_iff ok).mp seen)
      exact diff (Event.returned.inj eq).2.1
    · obtain ⟨_,ok⟩ := domain_iff.mp hb
      have eq := ((seen_iff ok).mp seen).symm.trans ((seen_iff ok).mp bb)
      exact diff (Event.returned.inj eq).1
  have loss := Loss.second mixed ⟨x,oldA⟩ novel
  exact ⟨oldA,oldB,mixed,loss,excludes loss⟩

end AbiLean.NeededAlternatives
