/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealRights

/-!
# From raw images and a proposed startup trace to a client observation

The semantics witnesses the permissions, hidden stores and caller path.
The evaluator predicts visible events without enumerating store orders.
Membership of a proposed order can also be checked.
-/
namespace AbiLean.SealCertificate
open SealScript SealOrder SealRun SealDomain
open PhaseFiles (Selected)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open PhaseCheck (Policy)
open DataPlan (Patch)

def Run (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (m : Mode) (es : Log) (r : Report) :=
  ∃ i, Selected h s pre b z i ∧ Ready b i ∧ Realizes (script b i) es ∧
    SealAccess.Permitted (lock b) es ∧ WithCalls v b z m es r i

def Observed (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (m : Mode) (events : List Mark) (r : Report) :=
  ∃ es, Run v h s pre b z m es r ∧ visible es = events

def Execution (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (m : Mode) (r : Report) :=
  ∃ events, Observed v h s pre b z m events r

def inspect (h : Host) (s : Search) (pre : Option File) (b : Bases)
    (z : Nat) (m : Mode) : Option (List Mark × Report) := do
  let i ← parse h s pre b z
  let r ← OwnerSearch.inspect h s pre m
  return (marks b i,r)

variable {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
  {v : Policy} {i : Option PhaseData.Inputs} {m : Mode} {es : Log}
  {events : List Mark} {r : Report} {ps : List Patch}

theorem realize (placed : Placed b) (sel : Selected h s pre b z i) (pages : Ready b i)
    (log : Realizes (script b i) es) (event : OwnerSearch.inspect h s pre m = some r) :
    Run v h s pre b z m es r := by
  refine ⟨_,sel,pages,log,?_,(agreement placed sel log).mpr event⟩
  apply (SealAccess.invariant log).mpr
  cases i with
  | none => simp [script,canonical,emit,SealAccess.Permitted,lock]
  | some x => exact SealRights.canonical_ok placed (sel.safe placed).valid _

theorem run_iff (placed : Placed b) :
    Run v h s pre b z m es r ↔
      (∃ i, parse h s pre b z = some i ∧ Realizes (script b i) es) ∧
        OwnerSearch.inspect h s pre m = some r := by
  constructor
  · rintro ⟨i,sel,pages,log,_,calls⟩
    exact ⟨⟨i,parse_iff.mpr ⟨sel,pages⟩,log⟩,(agreement placed sel log).mp calls⟩
  · rintro ⟨⟨i,parsed,log⟩,event⟩
    obtain ⟨sel,pages⟩ := parse_iff.mp parsed
    exact realize placed sel pages log event

theorem projection (placed : Placed b) :
    inspect h s pre b z m = some (events,r) ↔ Observed v h s pre b z m events r := by
  constructor
  · intro hit
    obtain ⟨i,parsed,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨_,event,eq⟩ := Option.bind_eq_some.mp hit
    obtain ⟨rfl,rfl⟩ := Prod.mk.inj (Option.some.inj eq)
    have log := SealOrder.canonical_ok (script b i)
    exact ⟨_,(run_iff placed).mpr ⟨⟨i,parsed,log⟩,event⟩,log.visible_eq⟩
  · rintro ⟨es,run,rfl⟩
    obtain ⟨⟨i,parsed,log⟩,event⟩ := (run_iff placed).mp run
    simp only [inspect,parsed,bind,Option.some_bind,event,log.visible_eq]
    rfl

theorem erase_iff (placed : Placed b) (dom : Domain h s pre b z) :
    Execution v h s pre b z m r ↔ OwnerSearch.inspect h s pre m = some r := by
  constructor
  · rintro ⟨_,_,run,_⟩
    exact ((run_iff placed).mp run).2
  · intro event
    obtain ⟨_,sel,ready⟩ := dom
    exact ⟨_,_,realize placed sel ready (SealOrder.canonical_ok _) event,rfl⟩

theorem previous_iff (placed : Placed b) (dom : Domain h s pre b z) (o : LiveInstall.Order) :
    Execution v h s pre b z m r ↔ PhaseCertificate.Execution o v h s pre m b z r := by
  rw [erase_iff placed dom,PhaseCertificate.snapshot placed (previous dom),
    ← OwnerCertificate.projection placed]

theorem coverage (placed : Placed b) (v : Policy) (m : Mode) :
    Domain h s pre b z ↔ ∃ ev a, Observed v h s pre b z m ev a ∧
      ∀ ev' a', Observed v h s pre b z m ev' a' → ev = ev' ∧ a = a' := by
  constructor
  · intro dom
    obtain ⟨_,r,run,_⟩ := (PhaseCertificate.coverage placed LiveInstall.normal v m).mp (previous dom)
    obtain ⟨ev,obs⟩ := (previous_iff placed dom LiveInstall.normal).mpr ⟨_,run⟩
    exact ⟨ev,r,obs,fun _ _ next =>
      Prod.mk.inj (Option.some.inj (((projection placed).mpr obs).symm.trans
        ((projection placed).mpr next)))⟩
  · rintro ⟨_,_,⟨_,⟨_,sel,pages,_⟩,_⟩,_⟩
    exact ⟨_,sel,pages⟩

def ordered (h : Host) (s : Search) (pre : Option File) (b : Bases)
    (z : Nat) (m : Mode) (ps : List Patch) : Option (List Mark × Report) := do
  let i ← parse h s pre b z
  if SealOrder.check (script b i) ps then inspect h s pre b z m else none

theorem ordered_iff (placed : Placed b) :
    ordered h s pre b z m ps = some (events,r) ↔
      ∃ es, Run v h s pre b z m es r ∧ visible es = events ∧ hidden es = ps := by
  constructor
  · intro hit
    obtain ⟨i,parsed,eq⟩ := Option.bind_eq_some.mp hit
    obtain ⟨check,hit⟩ := Option.ite_none_right_eq_some.mp eq
    obtain ⟨es,log,stores⟩ := SealOrder.check_iff.mp check
    obtain ⟨_,run,rfl⟩ := (projection (v := v) placed).mp hit
    obtain ⟨⟨_,other,otherLog⟩,event⟩ := (run_iff placed).mp run
    cases Option.some.inj (other.symm.trans parsed)
    exact ⟨es,(run_iff placed).mpr ⟨⟨i,parsed,log⟩,event⟩,
      log.visible_eq.trans otherLog.visible_eq.symm,stores⟩
  · rintro ⟨es,run,rfl,rfl⟩
    obtain ⟨⟨i,parsed,log⟩,_⟩ := (run_iff placed).mp run
    have ok := SealOrder.check_iff.mpr ⟨es,log,rfl⟩
    simp only [ordered,parsed,bind,Option.some_bind,if_pos ok]
    exact (projection placed).mpr ⟨es,run,rfl⟩

end AbiLean.SealCertificate
