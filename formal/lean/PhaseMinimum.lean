/- SPDX-License-Identifier: Apache-2.0 -/
import PhaseRealized
import LiveMinimum

/-!
# Attainment and sharp loss catalogs after dynamic initialization

The witnesses fix the raw directory contents before placement,
debugger address, initialization schedule and relocation order are
chosen. The two disjoint word payloads vary independently.
-/
namespace AbiLean.PhaseMinimum
open AliasWitness (host disjoint)
open AliasModel (Event Seen success)
open PhaseCertificate (Execution)
open PhaseScope (Domain)
open PhaseCheck (Policy)
open PhaseGuard (extraOK guarded edges)
open LiveInstall (Order)
open OwnerPlacement (Bases Placed)
open OwnerLoss (Witness ExitWitness)
open OwnerPath (Search)
open RelayFiles (File)
open PageModel (Mode normal)

set_option maxHeartbeats 3000000
set_option maxRecDepth 60000

variable {x y z : Nat} {c : Option File} {m : Mode} {e : Event} {b : Bases}

theorem stable : LiveMinimum.Stable extraOK :=
  LiveMinimum.stable_of PhaseGuard.data (fun _ => rfl) PhaseGuard.data_stable

def Attains (s : Search) (m : Mode) (e : Event) :=
  ∀ b, Placed b → ∀ z, z < 2^64 → ∀ o v,
    ∃ r, Execution o v host s none m b z r ∧ r.event = e

theorem lift (safe : extraOK c = true) (obs : Seen host c m e) :
    ∃ s, Attains s m e := by
  obtain ⟨s,u,base,chosen,_,embedded⟩ := LiveMinimum.selection obs
  have eq := Option.some.inj ((OwnerFiles.demand_iff.mpr ⟨u,base,rfl⟩).symm.trans
    OwnerWitness.client)
  have valid : extraOK (OwnerPath.select s OwnerWitness.request.need) = true := by
    rw [← eq]
    change extraOK (OwnerPath.select s u.need) = true
    rw [OwnerPath.select_iff.mpr chosen,safe]
  refine ⟨s,?_⟩
  intro b placed z debug o v
  obtain ⟨_,hit,seen⟩ := (embedded.event_iff placed).mp obs
  exact ⟨_,PhaseRealized.of_files hit placed debug o v valid rfl,seen⟩

theorem baseline : ∃ s, Attains s normal (.returned 7 11 123) :=
  lift (List.all_eq_true.mp guarded disjoint (List.mem_of_getElem? (n := 2) rfl))
    AliasWitness.baseline

/-- All 2^64 ordered pairs, using a single selected provider and no preload. -/
theorem all_pairs (a : x < 2^32) (b : y < 2^32) : ∃ s, Attains s normal (success x y) := by
  obtain ⟨_,safe,seen⟩ := LiveMinimum.edit_seed_for stable guarded LiveMinimum.room a b
  exact lift safe seen

theorem observations (member : e ∈ AliasWitness.observations) : ∃ s m, Attains s m e := by
  obtain ⟨_,m,safe,seen⟩ := LiveMinimum.observations_for stable guarded edges member
  obtain ⟨s,all⟩ := lift safe seen
  exact ⟨s,m,all⟩

private theorem observed (placed : Placed b) (debug : z < 2^64)
    (member : e ∈ AliasWitness.observations) :
    ∃ s m r, Domain host s none b z ∧ OwnerCertificate.Execution host s none m b r ∧
      r.event = e := by
  obtain ⟨s,m,all⟩ := observations member
  obtain ⟨r,run,eq⟩ := all b placed z debug LiveInstall.normal PhaseCheck.ordinary
  have dom := PhaseCertificate.admitted run
  exact ⟨s,m,r,dom,(PhaseCertificate.snapshot placed dom).mp run,eq⟩

theorem realized (placed : Placed b) (debug : z < 2^64) : ∀ k ∈ AliasContract.catalog, ∃ s m,
    Domain host s none b z ∧ Witness host s none m 7 11 k := by
  have all : ∀ k ∈ AliasContract.catalog, ∃ e ∈ AliasWitness.observations,
      AliasContract.At 7 11 e k := by decide +kernel
  intro k mem
  obtain ⟨e,member,tag⟩ := all k mem
  obtain ⟨s,m,_,dom,hit,eq⟩ := observed placed debug member
  exact ⟨s,m,dom,(OwnerLoss.witness_iff placed hit).mpr (eq.symm ▸ tag)⟩

theorem exit_realized (placed : Placed b) (debug : z < 2^64) : ∀ k ∈ AliasExit.catalog, ∃ s m,
    Domain host s none b z ∧ ExitWitness host s none m 7 11 k := by
  have all : ∀ k ∈ AliasExit.catalog, ∃ e ∈ AliasWitness.observations,
      AliasExit.At 7 11 e k := by decide +kernel
  intro k mem
  obtain ⟨e,member,tag⟩ := all k mem
  obtain ⟨s,m,_,dom,hit,eq⟩ := observed placed debug member
  exact ⟨s,m,dom,(OwnerLoss.exit_witness_iff placed hit).mpr (eq.symm ▸ tag)⟩

theorem necessary (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy)
    {labels : List AliasContract.Cause}
    (full : ∀ s pre m, Domain host s pre b z →
      (¬ ∃ r, Execution o v host s pre m b z r ∧ r.event = .returned 7 11 123) →
      ∃ k ∈ labels, Witness host s pre m 7 11 k) : 30 ≤ labels.length := by
  obtain ⟨_,old⟩ := baseline
  obtain ⟨_,previous,ret⟩ := old b placed z debug o v
  rw [← AliasContract.size.1]
  apply FiniteViews.cardinality AliasContract.size.2
  intro k mem
  obtain ⟨s,m,dom,w⟩ := realized placed debug k mem
  obtain ⟨_,known,_⟩ := (OwnerCertificate.coverage placed m).mp (PhaseScope.previous dom)
  have fail := (PhaseCertificate.pair_loss (m := m) placed placed o v previous ret dom).mpr
    ⟨k,mem,w,fun _ => OwnerLoss.unique placed known w⟩
  obtain ⟨l,hit,other⟩ := full s none m dom fail
  exact (OwnerLoss.unique placed known w other).symm ▸ hit

theorem exit_necessary (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy)
    {labels : List AliasExit.Cause}
    (full : ∀ s pre m, Domain host s pre b z →
      (¬ ∃ r x y, Execution o v host s pre m b z r ∧ r.event = .returned x y 123) →
      ∃ k ∈ labels, ExitWitness host s pre m 7 11 k) : 23 ≤ labels.length := by
  obtain ⟨_,old⟩ := baseline
  obtain ⟨_,previous,ret⟩ := old b placed z debug o v
  rw [← AliasExit.size.1]
  apply FiniteViews.cardinality AliasExit.size.2
  intro k mem
  obtain ⟨s,m,dom,w⟩ := exit_realized placed debug k mem
  obtain ⟨_,known,_⟩ := (OwnerCertificate.coverage placed m).mp (PhaseScope.previous dom)
  have fail := (PhaseCertificate.exit_loss (m := m) placed placed o v previous ret dom).mpr
    ⟨k,mem,w,fun _ => OwnerLoss.exit_unique placed known w⟩
  obtain ⟨l,hit,other⟩ := full s none m dom fail
  exact (OwnerLoss.exit_unique placed known w other).symm ▸ hit

#print axioms baseline
#print axioms all_pairs
#print axioms realized
#print axioms exit_realized
#print axioms necessary
#print axioms exit_necessary

end AbiLean.PhaseMinimum
