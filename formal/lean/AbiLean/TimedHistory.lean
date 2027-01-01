/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedSession

/-!
# Trace a live handle back to the opening that installed the provider

The reader that currently makes a call need not have been the first
reader. An unsuccessful acquisition leaves a resident group alone.
-/
namespace AbiLean.TimedSession
open GnuImage (Raw)
open TimedLookup (Admitted lookup)

variable {l r : Raw} {fs : Images} {s t u : State} {p : Lease} {k : Key}
  {xs ys : List Row} {a : Row} {right : Bool} {o : Option Pair}

theorem Run.append_iff :
    Run l r fs s (xs ++ ys) t ↔ ∃ mid, Run l r fs s xs mid ∧ Run l r fs mid ys t := by
  induction xs generalizing s with
  | nil =>
    constructor
    · exact fun h => ⟨s,.nil s,h⟩
    · rintro ⟨_,h,ok⟩; cases h; exact ok
  | cons head xs ih =>
    constructor
    · intro h
      cases h with
      | cons first tail =>
        obtain ⟨_,left,last⟩ := ih.mp tail
        exact ⟨_,.cons first left,last⟩
    · rintro ⟨_,left,last⟩
      cases left with
      | cons first tail => exact .cons first (ih.mpr ⟨_,tail,last⟩)

theorem Run.snoc (head : Run l r fs s xs t) (one : Step l r fs t a u) :
    Run l r fs s (xs ++ [a]) u := Run.append_iff.mpr ⟨_,head,.cons one (.nil _)⟩

def Holding (s : State) (k : Key) (o : Option Pair) :=
  ∃ p, s.pin = some p ∧ p.key = k ∧ p.atOpen = o

def Holds (l r : Raw) (fs : Images) (s : State) (xs : List Row) (k : Key) (o : Option Pair) :=
  ∀ pre post, xs = pre ++ post → ∀ t, Run l r fs s pre t → Holding t k o

theorem Source.unique (one : Source s p) {q} (two : Source s q) : p = q :=
  Option.some.inj ((source_iff.mpr one).symm.trans (source_iff.mpr two))

theorem Step.unique (one : Step l r fs s a t) (two : Step l r fs s a u) : t = u := by
  cases one <;> cases two
  all_goals first | rfl | (congr 1; exact Source.unique (by assumption) (by assumption)) |
    (rename_i x _ _ y _; cases Option.some.inj (x.symm.trans y); rfl)

theorem Run.unique (one : Run l r fs s xs t) (two : Run l r fs s xs u) : t = u := by
  induction one with
  | nil => cases two; rfl
  | cons h _ ih =>
    cases two with
    | cons a b => cases h.unique a; exact ih b

theorem Holds.snoc (ok : Holds l r fs s xs k o) (head : Run l r fs s xs t)
    (one : Step l r fs t a u) (pinned : Holding u k o) :
    Holds l r fs s (xs ++ [a]) k o := by
  intro pre post eq state history
  by_cases short : pre.length ≤ xs.length
  · have cut : pre = xs.take pre.length := by
      have e := congrArg (List.take pre.length) eq
      rw [List.take_append_of_le_length short,List.take_left] at e
      exact e.symm
    exact ok pre (xs.drop pre.length) (by exact (List.take_append_drop pre.length xs).symm.trans (congrArg (· ++ xs.drop pre.length) cut.symm)) state history
  · have len := congrArg List.length eq
    simp at len
    have empty : post = [] := List.eq_nil_of_length_eq_zero (by omega)
    rw [empty,List.append_nil] at eq
    subst pre
    cases (head.snoc one).unique history
    exact pinned

def Installed (l r : Raw) (fs : Images) (s : State) (k : Key) (right : Bool) (t : State) :=
  s.pin = none ∧ s.path = some k ∧
    Step l r fs s (.openReader right,.opened .ready) t

def Origin (l r : Raw) (fs : Images) (xs : List Row) (t : State) (p : Lease) :=
  ∃ pre post first s u,
    xs = pre ++ (.openReader first,.opened .ready) :: post ∧
    Run l r fs start pre s ∧ Installed l r fs s p.key first u ∧
    p.atOpen = s.old ∧ Run l r fs u post t ∧ Holds l r fs u post p.key s.old

private theorem keep (prior : Origin l r fs xs s p) (one : Step l r fs s a t)
    {q : Lease} (pin : t.pin = some q) (key : q.key = p.key) (time : q.atOpen = p.atOpen) :
    Origin l r fs (xs ++ [a]) t q := by
  obtain ⟨pre,post,first,before,after,rfl,old,new,age,tail,held⟩ := prior
  rw [Origin,key,time]
  exact ⟨pre,post ++ [a],first,before,after,by simp,old,new,age,tail.snoc one,
    held.snoc tail one ⟨q,pin,key,time.trans age⟩⟩

private theorem extend (history : Run l r fs start xs s)
    (prior : ∀ p, s.pin = some p → Origin l r fs xs s p)
    (one : Step l r fs s a t) (pin : t.pin = some p) :
    Origin l r fs (xs ++ [a]) t p := by
  cases one with
  | publish k => exact keep (prior p pin) (.publish k) pin rfl rfl
  | write ha hb => exact keep (prior p pin) (.write ha hb) pin rfl rfl
  | call live held result => exact keep (prior p pin) (.call live held result) pin rfl rfl
  | @close q right live held =>
    have id : p = q.set right false := by
      simp only [release] at pin
      split at pin
      · exact (Option.some.inj pin).symm
      · contradiction
    subst p
    exact keep (prior q live) (.close live held) pin
      (by cases right <;> rfl) (by cases right <;> rfl)
  | @acquire q right status src free bind =>
    by_cases ready : status = .ready
    · subst status
      have id : p = q.set right true := (Option.some.inj pin).symm
      subst p
      cases src with
      | kept live =>
        exact keep (prior q live) (.acquire (.kept live) free bind) pin
          (by cases right <;> rfl) (by cases right <;> rfl)
      | @new k cold path =>
        have step := Step.acquire (.new cold path) free bind
        have key : (Lease.set ⟨k,s.old,false,false⟩ right true).key = k := by cases right <;> rfl
        have age : (Lease.set ⟨k,s.old,false,false⟩ right true).atOpen = s.old := by cases right <;> rfl
        refine ⟨xs,[],right,s,_,rfl,history,⟨cold,by rw [key]; exact path,step⟩,age,.nil _,?_⟩
        intro pre post eq t same
        have empty := (List.append_eq_nil.mp eq.symm).1
        subst pre; cases same
        exact ⟨_,pin,rfl,age⟩
    · have live : s.pin = some p := by simpa [bindResult,ready] using pin
      exact keep (prior p live) (.acquire src free bind) pin rfl rfl

theorem Run.origin (history : Run l r fs start xs s) (pin : s.pin = some p) :
    Origin l r fs xs s p := by
  rw [← List.reverse_reverse xs] at history ⊢
  generalize xs.reverse = ys at history ⊢
  induction ys generalizing s p with
  | nil => cases history; contradiction
  | cons a ys ih =>
    rw [List.reverse_cons] at history ⊢
    obtain ⟨mid,head,tail⟩ := Run.append_iff.mp history
    cases tail with
    | cons one last =>
      cases last
      exact extend head (fun _ h => ih h head) one pin

def Ready (l r : Raw) (fs : Images) (s : State) :=
  ∀ p, s.pin = some p → ∀ right, p.has right = true →
    ∃ i, Admitted l r (fs p.key) i ∧ lookup i right = .ready

theorem Step.ready (one : Step l r fs s a t) (ok : Ready l r fs s) : Ready l r fs t := by
  intro p pin right held
  cases one with
  | publish | write | call => exact ok _ pin _ held
  | @close q side live _ =>
    simp only [release] at pin
    split at pin
    · cases Option.some.inj pin
      cases side <;> cases right <;> first | exact ok _ live _ held | contradiction
    · contradiction
  | @acquire q side status src free bind =>
    by_cases hit : status = .ready
    · subst status
      have id : p = q.set side true := (Option.some.inj pin).symm
      subst p
      obtain ⟨i,admitted,effects⟩ := bind
      have took := (TimedLookup.ordered_iff admitted).mp (effects 0 0)
      by_cases same : side = right
      · subst right
        cases side <;> exact ⟨i,admitted,took.1⟩
      · cases src with
        | kept live =>
          cases side <;> cases right <;> first | exact ok _ live _ held | contradiction
        | new cold path => cases side <;> cases right <;> contradiction
    · exact ok _ (by simpa [bindResult,hit] using pin) _ held

theorem Run.ready (run : Run l r fs s xs t) (ok : Ready l r fs s) : Ready l r fs t := by
  induction run with
  | nil => exact ok
  | cons one _ ih => exact ih (one.ready ok)

theorem Run.live (run : Run l r fs start xs s) : Ready l r fs s :=
  run.ready (by intro p no; contradiction)

end AbiLean.TimedSession
