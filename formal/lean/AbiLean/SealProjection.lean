/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealAtlas
import AbiLean.SealCount

/-!
# A finite cover for the visible marks, and every possible hidden order

The observed client report remains part of a run. It is forgotten only
for the ten-view bound. In particular the representative deployments
below need not cover the set of returned words.
-/
namespace AbiLean.SealProjection
open SealScript SealOrder SealAtlas SealCertificate
open PhaseData (Inputs)
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open PhaseCheck (Policy)
open DataPlan (Patch)
open SealDomain (parse Domain)

variable {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
  {v : Policy} {i : Option Inputs} {m : Mode} {ev : List Mark} {r : Report}

theorem parses (placed : Placed b) (parsed : parse h s pre b z = some i) :
    Observed v h s pre b z m ev r ↔
      ev = encode (classify i) ∧ OwnerSearch.inspect h s pre m = some r := by
  rw [← projection placed,inspect,parsed]
  cases hit : OwnerSearch.inspect h s pre m with
  | none => simp
  | some rep => simp [factors,eq_comm]

theorem total (placed : Placed b) (parsed : parse h s pre b z = some i)
    (v : Policy) (m : Mode) :
    ∃ r, Observed v h s pre b z m (encode (classify i)) r := by
  obtain ⟨sel,pages⟩ := SealDomain.parse_iff.mp parsed
  obtain ⟨_,r,obs,_⟩ := (coverage placed v m).mp ⟨i,sel,pages⟩
  exact ⟨_,(parses placed parsed).mpr ⟨rfl,((parses placed parsed).mp obs).2⟩⟩

theorem histories (placed : Placed b) (parsed : parse h s pre b z = some i)
    (obs : Observed v h s pre b z m ev r) :
    let hs := SealCount.histories b i
    hs.Nodup ∧ hs.length = SealCount.count i ∧
      ∀ ps, ps ∈ hs ↔
        ∃ es, Run v h s pre b z m es r ∧ visible es = ev ∧ hidden es = ps := by
  obtain ⟨nd,size,all⟩ := SealCount.enumerated b i
  refine ⟨nd,size,fun ps => ?_⟩
  rw [all,← ordered_iff placed (v := v)]
  simp only [ordered,parsed,bind,Option.some_bind,(projection placed).mpr obs]
  split
  · exact iff_of_true (SealOrder.check_iff.mp (by assumption)) rfl
  · exact iff_of_false (fun h => by rename_i neg; exact neg (SealOrder.check_iff.mpr h)) (by simp)

theorem same_bytes (placed : Placed b) {x : Inputs}
    (parsed : parse h s pre b z = some (some x)) {es fs : Log}
    (one : Run v h s pre b z m es r) (two : Run v h s pre b z m fs r) :
    SealRun.finalMemory x b z es = SealRun.finalMemory x b z fs := by
  obtain ⟨⟨_,u,a⟩,_⟩ := (run_iff placed).mp one
  obtain ⟨⟨_,w,c⟩,_⟩ := (run_iff placed).mp two
  cases Option.some.inj (u.symm.trans parsed)
  cases Option.some.inj (w.symm.trans parsed)
  exact SealRun.same_bytes ((SealDomain.parse_iff.mp parsed).1.safe placed) a c

def patterns := catalog.map encode

theorem ten : patterns.length = 10 ∧ patterns.Nodup := by
  refine ⟨by simp [patterns,shape.1],?_⟩
  unfold patterns List.Nodup
  rw [List.pairwise_map]
  exact List.Pairwise.imp (fun ne eq => ne (distinct.mp eq)) shape.2

theorem upper (placed : Placed b) (obs : Observed v h s pre b z m ev r) : ev ∈ patterns := by
  obtain ⟨es,run,rfl⟩ := obs
  obtain ⟨⟨i,_,log⟩,_⟩ := (run_iff placed).mp run
  rw [log.visible_eq]
  exact List.mem_map.mpr ⟨_,complete (classify i),(factors b i).symm⟩

structure Deployment where
  search : Search
  prior : Option File
  bases : Bases
  debug : Nat
  mode : Mode
  policy : Policy

def Seen (h : Host) (d : Deployment) (ev : List Mark) :=
  Placed d.bases ∧ ∃ r, Observed d.policy h d.search d.prior d.bases d.debug d.mode ev r

theorem only (d : Deployment) (a : Seen h d ev) {ev'} (c : Seen h d ev') : ev = ev' := by
  obtain ⟨p,_,one⟩ := a
  obtain ⟨_,_,two⟩ := c
  exact (Prod.mk.inj (Option.some.inj
    (((projection p).mpr one).symm.trans ((projection p).mpr two)))).1

/-- A subset of any family, even an infinite one. This is an existence
statement, with no requirement that membership be decidable. -/
theorem cover (h : Host) (family : Deployment → Prop) :
    ∃ ds : List Deployment, ds.length ≤ 10 ∧ (∀ d ∈ ds, family d) ∧
      ∀ e, FiniteViews.Views (Seen h) family e ↔ FiniteViews.Views (Seen h) (· ∈ ds) e := by
  obtain ⟨ds,size,sub,all⟩ := FiniteViews.choose_views (Seen h) family patterns
  rw [ten.1] at size
  refine ⟨ds,size,sub,fun e => ⟨fun old => all e ?_ old,?_⟩⟩
  · obtain ⟨_,_,place,_,obs⟩ := old
    exact upper place obs
  · rintro ⟨d,mem,hit⟩
    exact ⟨d,sub d mem,hit⟩

end AbiLean.SealProjection
