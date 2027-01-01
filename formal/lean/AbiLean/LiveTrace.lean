/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveDrive
import AbiLean.LiveCertificate

/-!
# From binary input to a trace and its client observation

The outer option distinguishes an unsupported input. An absent tape
inside a successful inspection is the missing dependency case.
The trace is computed by running the live loop. The report is computed
by the proved projection, with the same writes passed to the CPU.
-/
namespace AbiLean.LiveTrace
open AliasFiles (Host Base Data Primary Supplied)
open OwnerFiles (Preload)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open OwnerPath (Search)
open LiveInstall (Order)
open LiveExecution (finish first both)
open LiveCertificate (Execution)
open PageModel (Mode)
open RelayFiles (File)

abbrev Trace := Option (LiveLoop.Tape LivePlan.Status)

def trace (o : Order) (u : Base) (c pre : Option File) (b : Bases) : Option Trace := do
  match c with
  | none => return none
  | some f =>
    let d ← AliasFiles.parseData u f
    match pre with
    | none => return some (← LiveDrive.single o u d b)
    | some g =>
      let i ← PageImage.parse g.2
      let t ← AliasTables.ownerData i
      return some (← LiveDrive.dual o u d t b)

def inspect (o : Order) (h : Host) (s : Search) (pre : Option File) (m : Mode) (b : Bases) :
    Option (Trace × Report) := do
  let r ← LiveCertificate.inspect h s pre m
  let u ← AliasFiles.parseBase h
  let tr ← trace o u (OwnerPath.select s u.need) pre b
  return (tr,r)

inductive Local (o : Order) (u : Base) (c pre : Option File) (m : Mode) (b : Bases) :
    Trace → Report → Prop
  | absent (missing : c = none) (valid : ∀ g, pre = some g → ∃ t, Preload u g t)
      (bad : RelayLink.Failure (AliasLink.world u none) .dependency) :
      Local o u c pre m b none ⟨none,.dependency⟩
  | single {f d ps status r} (found : c = some f) (plain : pre = none)
      (file : Supplied u f d) (steps : LiveInstall.Single o u d b ps status)
      (stop : finish (first u d m b r ps) r status) :
      Local o u c pre m b (some ⟨ps,status⟩) r
  | dual {f g d t ps status r} (found : c = some f) (loaded : pre = some g)
      (file : Supplied u f d) (extra : Preload u g t) (steps : LiveInstall.Dual o u d t b ps status)
      (stop : finish (both u d t m b r ps) r status) :
      Local o u c pre m b (some ⟨ps,status⟩) r

def Observed (o : Order) (h : Host) (s : Search) (pre : Option File) (m : Mode) (b : Bases)
    (tr : Trace) (r : Report) :=
  ∃ u c, Primary h u ∧ OwnerPath.Chosen s u.need c ∧ LiveRead.guard h c pre = true ∧
    Local o u c pre m b tr r

variable {o : Order} {h : Host} {s : Search} {u : Base} {c pre : Option File}
  {m : Mode} {b : Bases} {tr : Trace} {r : Report}

theorem local_trace (placed : Placed b) (base : Primary h u) (ok : LiveRead.guard h c pre = true)
    (run : Local o u c pre m b tr r) : trace o u c pre b = some tr := by
  cases run with
  | absent missing => rw [missing]; rfl
  | single found plain file steps =>
    subst c pre
    obtain ⟨rfl,rfl⟩ := (LiveInstall.single_iff base file ok placed).mp steps
    simp only [trace,AliasFiles.parseData_iff.mpr file,bind,Option.some_bind,
      LiveDrive.single_eq base file (LiveExact.single_guard base file ok placed) placed]
    <;> rfl
  | @dual f g d t ps status r found loaded file extra steps =>
    subst c pre
    obtain ⟨rfl,rfl⟩ := (LiveInstall.dual_iff base file extra ok placed).mp steps
    simp only [trace,AliasFiles.parseData_iff.mpr file,bind,Option.some_bind,
      (PageImage.parse_iff _ _).mpr extra.1.1,
      (AliasTables.owner_iff _ t).mpr ⟨rfl,extra.1.2⟩,
      LiveDrive.dual_eq base file extra (LiveExact.dual_guard base file extra ok placed) placed]
    <;> rfl

theorem erase : (∃ tr, Observed o h s pre m b tr r) ↔ Execution o h s pre m b r := by
  constructor
  · rintro ⟨tr,u,c,base,chosen,ok,localRun⟩
    refine ⟨(LiveCertificate.chosen base chosen).trans ok,u,c,base,chosen,?_⟩
    cases localRun with
    | absent missing valid bad => exact .absent base missing valid bad
    | single found plain file steps stop => exact .single base found plain file ⟨_,_,steps,stop⟩
    | dual found loaded file extra steps stop =>
      exact .dual base found loaded file extra ⟨_,_,steps,stop⟩
  · rintro ⟨ok,u,c,base,pick,run⟩
    have safe := (LiveCertificate.chosen base pick).symm.trans ok
    cases run with
    | absent other gone valid bad =>
      cases base.unique other
      exact ⟨_,_,_,base,pick,safe,.absent gone valid bad⟩
    | single other found plain file run =>
      cases base.unique other
      obtain ⟨_,_,steps,stop⟩ := run
      exact ⟨_,_,_,base,pick,safe,.single found plain file steps stop⟩
    | dual other found loaded file extra run =>
      cases base.unique other
      obtain ⟨_,_,steps,stop⟩ := run
      exact ⟨_,_,_,base,pick,safe,.dual found loaded file extra steps stop⟩

theorem computes (placed : Placed b) (seen : Observed o h s pre m b tr r) :
    inspect o h s pre m b = some (tr,r) := by
  have event := (LiveCertificate.projection placed).mpr (erase.mp ⟨tr,seen⟩)
  obtain ⟨u,c,base,pick,ok,steps⟩ := seen
  simp only [inspect,event,AliasFiles.parseBase_iff.mpr base,bind,Option.some_bind,
    OwnerPath.select_iff.mpr pick,local_trace placed base ok steps]
  <;> rfl

theorem projection (placed : Placed b) :
    inspect o h s pre m b = some (tr,r) ↔ Observed o h s pre m b tr r := by
  refine ⟨fun hit => ?_,computes placed⟩
  have result := hit
  unfold inspect at hit
  obtain ⟨event,read,rest⟩ := Option.bind_eq_some.mp hit
  obtain ⟨_,_,step⟩ := Option.bind_eq_some.mp rest
  obtain ⟨_,_,pair⟩ := Option.bind_eq_some.mp step
  cases (Prod.mk.inj (Option.some.inj pair)).2
  obtain ⟨_,run⟩ := erase.mpr ((LiveCertificate.projection (o := o) placed).mp read)
  cases Option.some.inj ((computes placed run).symm.trans result)
  exact run

theorem coverage (placed : Placed b) (o : Order) (m : Mode) :
    LiveCertificate.Domain h s pre ↔ ∃ tr r, Observed o h s pre m b tr r ∧
      ∀ tr' r', Observed o h s pre m b tr' r' → tr = tr' ∧ r = r' := by
  rw [LiveCertificate.coverage placed o m]
  constructor
  · rintro ⟨r,run,_⟩
    obtain ⟨tr,seen⟩ := erase.mpr run
    exact ⟨tr,r,seen,fun _ _ other => Prod.mk.inj
      (Option.some.inj ((computes placed seen).symm.trans (computes placed other)))⟩
  · rintro ⟨tr,r,seen,unique⟩
    refine ⟨r,erase.mp ⟨tr,seen⟩,?_⟩
    intro v run
    obtain ⟨t,other⟩ := erase.mpr run
    exact (unique t v other).2

end AbiLean.LiveTrace
