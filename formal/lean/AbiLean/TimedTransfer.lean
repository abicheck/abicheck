/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedPayload
import AbiLean.TimedReader

/-!
# Every accepted read has a placed reader execution

Split the actual command prefix at the opening which installed this
instance. All earlier data edits determine its initial file. Subsequent
edits on that object run against private pages after relocation.
Project each reader separately. Both choices of whether this reader
or the other one initialized the provider give the same call result.
-/
namespace AbiLean.TimedTransfer
open TimedSession
open TimedLookup (Admitted lookup)
open TimedPayload (words atOpen edits)
open TimedReader (Call Placed memory)
open GnuImage (Raw)

def Realized (l r : Raw) (fs : Images) (prefixRows : List Row) (right : Bool) (x : Nat) :=
  ∃ pre post first cold resident s p i,
    prefixRows = pre ++ (.openReader first,.opened .ready) :: post ∧
    Run l r fs start pre cold ∧ Installed l r fs cold p.key first resident ∧
    Run l r fs resident post s ∧ Holds l r fs resident post p.key cold.old ∧
    s.pin = some p ∧ p.atOpen = cold.old ∧ p.has right = true ∧
    Admitted l r (fs p.key) i ∧ lookup i right = .ready ∧
    ∀ rb ob, Placed rb ob → ∀ loaded y,
      Call i right rb ob (memory i right loaded rb ob
        (atOpen (fs p.key) p.key pre) ⟨0,0⟩ (edits p.key post)) y ↔ y = x

variable {l r : Raw} {fs : Images} {s t : State} {xs pre post : List Row}
  {right : Bool} {x : Nat} {p : Lease}

theorem projected (history : Run l r fs start xs s) (live : s.pin = some p)
    (held : p.has right = true) (observed : Value l r fs s p right x) :
    Realized l r fs xs right x := by
  obtain ⟨pre,post,first,cold,resident,split,beginning,openAt,age,tail,heldAll⟩ :=
    history.origin live
  obtain ⟨i,good,ready⟩ := history.live p live right held
  refine ⟨pre,post,first,cold,resident,s,p,i,split,beginning,openAt,tail,heldAll,
    live,age,held,good,ready,?_⟩
  intro rb ob placed loaded y
  let m := atOpen (fs p.key) p.key pre
  have firstBytes : words m.files = backing (fs p.key) p.key cold.old :=
    TimedPayload.prepared p.key beginning
  have same : resident.old = cold.old := by
    obtain ⟨_,_,step⟩ := openAt
    cases step
    rfl
  have lastBytes := TimedPayload.replay p.key tail m.files (same.symm ▸ firstBytes)
  have used := TimedReader.execute m ⟨0,0⟩ loaded good ready placed (TimedPayload.only p.key post)
  have result :
      (if right = false ∨ i.d.q = 12284 then (words m.files).1
       else (words (TimedPage.files m.files (edits p.key post))).2) = x := by
    rw [firstBytes,lastBytes,← age]
    cases observed with
    | frozen file lower =>
      cases good.unique file
      rw [if_pos lower]
    | clean file upper second =>
      cases good.unique file
      rw [if_neg (by simp [upper,second])]
  have call : Call i right rb ob (memory i right loaded rb ob m ⟨0,0⟩ (edits p.key post)) x :=
    result ▸ used
  exact ⟨fun other => other.unique call,by rintro rfl; exact call⟩

def Executed (l r : Raw) (fs : Images) (log : String) :=
  ∃ rows s, parse log = some rows ∧ Run l r fs start rows s ∧ s.pin = none ∧
    ∀ pre post right x, rows = pre ++ (.read right,.value x) :: post →
      Realized l r fs pre right x

theorem certified_iff {log : String} :
    Certified l r fs log ↔ Executed l r fs log := by
  constructor
  · rintro ⟨rows,last,parsed,full,closed⟩
    refine ⟨_,_,parsed,full,closed,?_⟩
    intro pre post right x split
    rw [split] at full
    obtain ⟨s,head,rest⟩ := Run.append_iff.mp full
    cases rest with
    | cons one _ =>
      cases one with
      | call live held seen => exact projected head live held seen
  · rintro ⟨_,_,parse,run,closed,_⟩
    exact ⟨_,_,parse,run,closed⟩

theorem accept_iff {log : String} {catalog : Catalog}
    (all : ∀ k, summary l r (fs k) = some (catalog k)) :
    accept catalog log = true ↔ Executed l r fs log :=
  (raw_iff all).trans certified_iff

end AbiLean.TimedTransfer
