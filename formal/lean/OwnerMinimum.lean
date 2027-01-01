/- SPDX-License-Identifier: Apache-2.0 -/
import AliasSharp
import AbiLean.OwnerLoss

/-!
# Sharp loss catalogs and route-free probes on actual search paths

A required library from the single-provider experiment can be the only
hit in the directory search. The absence case uses the same search with
no hits. After hiding the route, every mode has exactly the old event.
This supplies lower bounds for the larger domain, even when optional
earlier providers and arbitrary directory orders are admitted.
-/
namespace AbiLean.OwnerMinimum
open OwnerPath (Search)
open OwnerCertificate (Domain Execution)
open OwnerPlacement (Placed Bases)
open OwnerProbes (events Includes)
open OwnerLoss (Witness ExitWitness)
open AliasFiles (Host)
open AliasModel (Seen Event)
open AliasWitness (host)
open PageModel (Mode normal)
open AliasProbes (boundary)
open RelayFiles (File)

variable {h : Host} {c : Option File} {s : Search} {b : Bases}
  {m : Mode} {e : Event}

def Lifts (h : Host) (c : Option File) (s : Search) :=
  ∀ m, events (OwnerSearch.inspect h s none) m = AliasModel.inspect h c m

theorem embedding (dom : AliasModel.Domain h c) :
    ∃ s, Domain h s none ∧ Lifts h c s := by
  obtain ⟨u,base,files⟩ := dom
  let s := OwnerPath.two u.need c none
  have found : OwnerPath.select s u.need = c := by
    unfold s
    cases c with
    | none => rw [OwnerPath.two_select]; rfl
    | some f =>
      obtain ⟨_,file⟩ := files f rfl
      exact OwnerPath.two_first file.2.2.1 none
  refine ⟨s,⟨u,c,base,OwnerPath.select_iff.mp found,u,base,files,by simp⟩,?_⟩
  intro m
  rw [events,OwnerSearch.inspect_of base,found]
  cases c with
  | none =>
    rw [OwnerCertificate.absent base (by simp)]
    simp [AliasModel.inspect,bind,AliasFiles.parseBase_iff.mpr base]
  | some f =>
    obtain ⟨d,file⟩ := files f rfl
    rw [OwnerSingle.plain base file]
    cases AliasModel.inspect h (some f) m with
    | none => rfl
    | some observed => cases observed <;> rfl

theorem Lifts.event_iff (lifted : Lifts h c s) (placed : Placed b) :
    Seen h c m e ↔ ∃ v, Execution h s none m b v ∧ v.event = e := by
  rw [← AliasModel.inspect_iff,← lifted m]
  change OwnerModel.Report.event <$> OwnerSearch.inspect h s none m = some e ↔ _
  rw [Option.map_eq_some]
  simp only [OwnerCertificate.projection placed]

theorem baseline :
    ∃ s, Domain host s none ∧ Lifts host AliasWitness.disjoint s ∧
      ∀ b, Placed b → ∃ v, Execution host s none normal b v ∧
        v.event = .returned 7 11 123 := by
  obtain ⟨s,dom,lifted⟩ := embedding (Seen.domain AliasWitness.baseline)
  exact ⟨s,dom,lifted,fun _ placed => (lifted.event_iff placed).mp AliasWitness.baseline⟩

theorem realized : ∀ k ∈ AliasContract.catalog, ∃ s m,
    Domain host s none ∧ Witness host s none m 7 11 k := by
  intro k mem
  obtain ⟨c,m,dom,w⟩ := AliasWitness.realized k mem
  obtain ⟨s,domain,lifted⟩ := embedding dom
  obtain ⟨e,seen⟩ := dom.total m
  obtain ⟨b,placed⟩ := OwnerPlacement.possible
  obtain ⟨v,run,eq⟩ := (lifted.event_iff placed).mp seen
  refine ⟨s,m,domain,(OwnerLoss.witness_iff placed run).mpr ?_⟩
  rw [eq]
  exact (AliasContract.witness_iff AliasWitness.baseline seen).mp w

theorem exit_realized : ∀ k ∈ AliasExit.catalog, ∃ s m,
    Domain host s none ∧ ExitWitness host s none m 7 11 k := by
  intro k mem
  obtain ⟨c,m,dom,w⟩ := AliasWitness.exit_realized k mem
  obtain ⟨s,domain,lifted⟩ := embedding dom
  obtain ⟨e,seen⟩ := dom.total m
  obtain ⟨b,placed⟩ := OwnerPlacement.possible
  obtain ⟨v,run,eq⟩ := (lifted.event_iff placed).mp seen
  refine ⟨s,m,domain,(OwnerLoss.exit_witness_iff placed run).mpr ?_⟩
  rw [eq]
  exact (AliasExit.witness_iff AliasWitness.baseline seen).mp w

theorem necessary (placed : Placed b) {labels : List AliasContract.Cause}
    (full : ∀ s pre m, Domain host s pre →
      (¬ ∃ v, Execution host s pre m b v ∧ v.event = .returned 7 11 123) →
      ∃ k ∈ labels, Witness host s pre m 7 11 k) : 30 ≤ labels.length := by
  obtain ⟨_,_,_,old⟩ := baseline
  obtain ⟨_,previous,ret⟩ := old b placed
  rw [← AliasContract.size.1]
  apply FiniteViews.cardinality AliasContract.size.2
  intro k mem
  obtain ⟨s,m,dom,w⟩ := realized k mem
  obtain ⟨_,run,_⟩ := (OwnerCertificate.coverage placed m).mp dom
  have fail := (OwnerLoss.pair_loss (m := m) placed placed previous ret dom).mpr
    ⟨k,mem,w,fun _ => OwnerLoss.unique placed run w⟩
  obtain ⟨l,hit,other⟩ := full s none m dom fail
  exact (OwnerLoss.unique placed run w other).symm ▸ hit

theorem exit_necessary (placed : Placed b) {labels : List AliasExit.Cause}
    (full : ∀ s pre m, Domain host s pre →
      (¬ ∃ v x y, Execution host s pre m b v ∧ v.event = .returned x y 123) →
      ∃ k ∈ labels, ExitWitness host s pre m 7 11 k) : 23 ≤ labels.length := by
  obtain ⟨_,_,_,old⟩ := baseline
  obtain ⟨_,previous,ret⟩ := old b placed
  rw [← AliasExit.size.1]
  apply FiniteViews.cardinality AliasExit.size.2
  intro k mem
  obtain ⟨s,m,dom,w⟩ := exit_realized k mem
  obtain ⟨_,run,_⟩ := (OwnerCertificate.coverage placed m).mp dom
  have fail := (OwnerLoss.exit_loss (m := m) placed placed previous ret dom).mpr
    ⟨k,mem,w,fun _ => OwnerLoss.exit_unique placed run w⟩
  obtain ⟨l,hit,other⟩ := full s none m dom fail
  exact (OwnerLoss.exit_unique placed run w other).symm ▸ hit

/-- With no route observed, every single mode has a counterexample
against the same fixed reference path with the pinned host. -/
theorem blind :
    ∃ s, Domain host s none ∧ Lifts host AliasWitness.same s ∧
      ∀ m, ∃ t, Domain host t none ∧
        events (OwnerSearch.inspect host s none) m = events (OwnerSearch.inspect host t none) m ∧
        ¬ Includes (OwnerSearch.inspect host s none) (OwnerSearch.inspect host t none) := by
  obtain ⟨s,dom,ref⟩ := embedding (Seen.domain AliasWitness.hidden_fault.2.1)
  refine ⟨s,dom,ref,?_⟩
  intro m
  obtain ⟨c,ok,eq,loss⟩ := AliasWitness.blind m
  obtain ⟨t,new,other⟩ := embedding ok
  refine ⟨t,new,by rw [ref m,other m,eq],?_⟩
  intro sub
  apply loss
  intro e possible
  obtain ⟨i,run⟩ := AliasCertificate.possible_iff.mp possible
  obtain ⟨j,matchEvent⟩ := sub i
  rw [ref i,other j] at matchEvent
  exact AliasCertificate.possible_iff.mpr ⟨j,matchEvent.symm.trans run⟩

/-- Distinguish the complete event tables of all admitted installations
of this frozen host by comparing observations at the listed modes. -/
def Separates (ms : List Mode) :=
  ∀ s pre t post, Domain host s pre → Domain host t post →
    ((∀ m, events (OwnerSearch.inspect host s pre) m =
        events (OwnerSearch.inspect host t post) m) ↔
      ∀ m ∈ ms, events (OwnerSearch.inspect host s pre) m =
        events (OwnerSearch.inspect host t post) m)

theorem probe_minimum :
    Separates [normal,boundary] ∧ ∀ ms, Separates ms → 2 ≤ ms.length := by
  constructor
  · intro s pre t post _ _
    exact OwnerProbes.two (OwnerProbes.classify_path _ _ _) (OwnerProbes.classify_path _ _ _)
  intro ms sep
  obtain ⟨s,dom,_,witness⟩ := blind
  have fail (m : Mode) (one : ∀ i ∈ ms, i = m) : False := by
    obtain ⟨t,new,agree,loss⟩ := witness m
    have all := (sep s none t none dom new).mpr (fun i hit => (one i hit).symm ▸ agree)
    exact loss (fun i => ⟨i,all i⟩)
  match ms with
  | [] => exact False.elim (fail normal (by simp))
  | [m] => exact False.elim (fail m (by simp))
  | _ :: _ :: _ => simp

#print axioms embedding
#print axioms baseline
#print axioms realized
#print axioms exit_realized
#print axioms necessary
#print axioms exit_necessary
#print axioms blind
#print axioms probe_minimum
end AbiLean.OwnerMinimum
