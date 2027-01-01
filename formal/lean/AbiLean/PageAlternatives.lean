/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageModes

/-!
# Comparing sets of possible outcomes

Each run selects an arbitrary pair of page permissions once. The old
and new choices need not agree. For this profile each event has a
canonical policy, independent of the candidate. Thus one old event
and one different new observation under its canonical policy certify
absence under *every* new policy.
-/
namespace AbiLean.PageAlternatives
open PageModel (Mode Event Seen Domain modes normal policy inspect)
open PageModes (normalize)
open RelayFiles (File)
open DataFiles (Host)

def May (h : Host) (c : Option File) (e : Event) := ∃ m, Seen h c m e

def Includes (h : Host) (old c : Option File) :=
  ∀ e, May h old e → May h c e

def replay : Event → Mode
  | .ran (.fault pc _ _ r) =>
    if pc = 7 then ⟨some r,none⟩ else ⟨none,some r⟩
  | _ => normal

def Lost (h : Host) (old c : Option File) (m : Mode) :=
  ∃ e t, Seen h old m e ∧ replay e = m ∧ Seen h c m t ∧ e ≠ t

variable {h : Host} {c old : Option File} {m : Mode} {e t : Event}

theorem member (e : Event) : replay e ∈ modes := by
  cases e with
  | ran o =>
    cases o with
    | fault pc _ _ r =>
      by_cases eq : pc = 7 <;> cases r <;> simp [replay,eq,modes]
    | returned => exact (show normal ∈ modes by decide)
  | _ => decide

private theorem canonical (seen : Seen h c m e) :
    (replay e = normal ∧ Seen h c normal e) ∨ replay e = normalize m := by
  cases seen with
  | dependency base missing fail => exact .inl ⟨rfl,.dependency base missing fail⟩
  | version base present file fail => exact .inl ⟨rfl,.version base present file fail⟩
  | symbol base present file fail => exact .inl ⟨rfl,.symbol base present file fail⟩
  | ran base present file linked access =>
    cases access with
    | returned _ _ left right =>
      exact .inl ⟨rfl,.ran base present file linked
        (.returned rfl (by intro j _; simp [normal,policy]) left right)⟩
    | slot closed => exact .inr (by simp [replay,normalize,closed])
    | @operand k r opened first =>
      obtain ⟨_,_,hit⟩ := first
      unfold policy at hit
      split at hit
      · simp [opened] at hit
      split at hit
      · right
        obtain ⟨s,d⟩ := m
        simp only [Mode.slot,Mode.data] at opened hit
        subst s d
        rfl
      · contradiction

theorem may_iff : May h c e ↔ Seen h c (replay e) e := by
  constructor
  · rintro ⟨m,obs⟩
    rcases canonical obs with ⟨eq,seen⟩ | eq
    · exact eq.symm ▸ seen
    · rw [eq]
      exact PageModes.seen_iff.mpr obs
  · exact fun seen => ⟨_,seen⟩

theorem loss (dom : Domain h c) :
    ¬ Includes h old c ↔ ∃ m ∈ modes, Lost h old c m := by
  constructor
  · intro fail
    obtain ⟨ev,hit⟩ := Classical.not_forall.mp fail
    have a : May h old ev := Classical.byContradiction (fun no => hit (fun x => False.elim (no x)))
    obtain ⟨v,seen⟩ := dom.total (replay ev)
    exact ⟨_,member ev,ev,v,may_iff.mp a,rfl,seen,fun eq => hit (fun _ => ⟨_,eq.symm ▸ seen⟩)⟩
  · rintro ⟨_,_,ev,t,a,rfl,b,ne⟩ sub
    exact ne ((may_iff.mp (sub _ ⟨_,a⟩)).unique b)

private theorem agree (ab : Includes h old c) (ba : Includes h c old)
    (a : Seen h old m e) (b : Seen h c m t) : e = t := by
  have matchA := may_iff.mp (ab e ⟨m,a⟩)
  have matchB := may_iff.mp (ba t ⟨m,b⟩)
  rcases canonical a with ⟨eq,_⟩ | eq
  · rw [eq] at matchA
    rcases canonical b with ⟨_,obs⟩ | eq'
    · exact matchA.unique obs
    · rw [eq'] at matchB
      exact a.unique (PageModes.seen_iff.mp matchB)
  · rw [eq] at matchA
    exact (PageModes.seen_iff.mp matchA).unique b

/-- Equality of the two sets even with independent choices is equivalent
to agreement for every shared choice. This relies on the ordered reads. -/
theorem same_iff (before : Domain h old) (after : Domain h c) :
    (Includes h old c ∧ Includes h c old) ↔ ∀ m, inspect h old m = inspect h c m := by
  constructor
  · rintro ⟨ab,ba⟩ m
    obtain ⟨x,a⟩ := before.total m
    obtain ⟨y,b⟩ := after.total m
    rw [a.checked,b.checked,agree ab ba a b]
  · intro same
    constructor
    · rintro e ⟨m,obs⟩
      exact ⟨m,PageModel.inspect_iff.mp ((same m).symm.trans obs.checked)⟩
    · rintro e ⟨m,obs⟩
      exact ⟨m,PageModel.inspect_iff.mp ((same m).trans obs.checked)⟩

end AbiLean.PageAlternatives
