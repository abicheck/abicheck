/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverExit
import DiscoverBits
import AbiLean.DiscoverWindows
import DiscoverIdentity

/-!
# Return pairs consistent with the strict executable checker

Hold one accepted baseline receipt fixed. Varying just eight bytes realizes
every possible pair, even if we compare against the larger input space of
all searches and preloads yielding a successful report with status 123.
-/
namespace AbiLean.DiscoverExact
open DiscoverAmbiguity (old path report)
open DiscoverPayload (edit Fits pair)
open DiscoverExit (verify argument)
open DiscoverFormat (Context)
open DiscoverTranscript (Evidence)
open OwnerPlacement (Placed Bases)
open AliasWitness (host)
open OwnerModel (Report)

variable {c : Context} {b : Bases} {z x y : Nat} {e : Evidence} {r : Report}
  (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64)
  (pass : verify c host (path old) none b z e = some r)
theorem status {s : OwnerPath.Search} {pre : Option RelayFiles.File}
    {u : Nat} (ok : verify c host s pre b z e = some r) (event : r.event = .returned x y u) :
    u = e.status := by
  have checked := (DiscoverExit.returned event).mp ok
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,code,_⟩ :=
    (DiscoverCheck.verify_iff PhaseCheck.ordinary).mp checked.1
  rw [event] at code
  exact Option.some.inj code

include valid placed debug pass
set_option maxRecDepth 60000
set_option maxHeartbeats 2000000

theorem baseline :
    DiscoverCheck.verify c host (path old) none b z e = some r ∧
    r = report 7 11 ∧ argument e.trace = some 123 := by
  have h := (DiscoverExit.verify_iff PhaseCheck.ordinary).mp pass
  have ok := (DiscoverCheck.verify_iff PhaseCheck.ordinary).mpr h.1
  have eq := (DiscoverAmbiguity.accepted valid placed debug ok).1
  exact ⟨ok,eq,(DiscoverExit.returned (x := 7) (y := 11) (status := 123)
    (congrArg OwnerModel.Report.event eq) |>.mp pass).2⟩

theorem edit_iff :
    verify c host (path (edit old x y)) none b z e = some (report x y) ↔ Fits true x y := by
  obtain ⟨ok,_,arg⟩ := baseline valid placed debug pass
  rw [DiscoverExit.returned (x := x) (y := y) (status := 123) rfl,
    ← DiscoverPayload.matches_iff valid placed debug ok true, arg]
  simp only [Option.some.injEq, true_implies,eq_comm]

theorem any_iff :
    (∃ s pre w u, verify c host s pre b z e = some w ∧
      w.event = .returned x y u) ↔ Fits true x y := by
  constructor
  · rintro ⟨s,pre,w,u,ok,event⟩
    have same : u = 123 := (status ok event).trans
      (status (x := 7) (y := 11) (u := 123) pass
        (congrArg OwnerModel.Report.event (baseline valid placed debug pass).2.1)).symm
    subst u
    obtain ⟨run,arg⟩ := (DiscoverExit.returned event).mp ok
    obtain ⟨a,d,_⟩ := DiscoverPayload.necessary run event
    have eq := Option.some.inj (arg.symm.trans (baseline valid placed debug pass).2.2)
    simp [Fits,DiscoverPayload.modulus,NeededMachine.result,NeededMachine.shifted] at eq ⊢
    omega
  · exact fun fits => ⟨_,_,_,123,(edit_iff valid placed debug pass).mpr fits,rfl⟩

theorem exact_count :
    (∀ i j : Fin (2^32), pair true i = pair true j → i = j) ∧
    ∀ a w, (∃ s pre u n, verify c host s pre b z e = some u ∧ u.event = .returned a w n)
      ↔ ∃ i : Fin (2^32), pair true i = (a,w) := by
  refine ⟨fun _ _ h => DiscoverPayload.unique true h,?_⟩
  intro a w
  rw [any_iff valid placed debug pass]
  constructor
  · exact DiscoverPayload.onto true
  · rintro ⟨i,eq⟩
    exact ((DiscoverPayload.pair_iff true i).mp eq).1

theorem no_receipt_decision :
    ¬ ∃ judge : Evidence → Prop, ∀ f w,
      verify c host (path f) none b z e = some w →
      (judge e ↔ w.event = .returned 7 11 123) := by
  rintro ⟨judge,right⟩
  have yes := (right old _ pass).mpr (congrArg OwnerModel.Report.event
    (baseline valid placed debug pass).2.1)
  have next := (edit_iff (x := 6) (y := 27) valid placed debug pass).mpr
    (by unfold Fits; decide)
  cases (right _ _ next).mp yes


/-- The minimum concerns the entire two-word edit family, with arbitrary
deterministic measurements of the file and the baseline evidence fixed. -/
theorem bits_iff (k : Nat) :
    (∃ (meter : RelayFiles.File → Fin (2^k)) (decode : Fin (2^k) → Nat × Nat),
      ∀ a w, verify c host (path (edit old a w)) none b z e = some (report a w) →
        decode (meter (edit old a w)) = (a,w)) ↔ 32 ≤ k := by
  simp only [edit_iff valid placed debug pass]
  exact DiscoverBits.bits_iff true k

end AbiLean.DiscoverExact

namespace AbiLean.DiscoverExecution
open PhaseData (members image)
open LiveSpace (base hi)
open DiscoverFormat (need)
open DiscoverCheck (Certified)
open DiscoverWindows (Preserves Covered Verified)
open DiscoverFootprint (Agree footprint)

/-- From one strict receipt to one deployment and one modeled run.
The checked open and mapping operations, byte comparisons, writes,
return pair and entry to the final syscall share those witnesses.
No prior assumption of the identity of the winning directory is needed. -/
theorem through_exit {c : DiscoverFormat.Context} {h : AliasFiles.Host} {s : OwnerPath.Search}
    {pre : Option RelayFiles.File} {b : OwnerPlacement.Bases} {z x y n : Nat}
    {e : DiscoverTranscript.Evidence} {r : OwnerModel.Report}
    (accepted : DiscoverExit.verify c h s pre b z e = some r)
    (event : r.event = .returned x y n) (v : PhaseCheck.Policy) :
    Certified v c h s pre b z e r ∧
    ∃ i o t ms ops,
      PhaseFiles.Selected h s pre b z (some i) ∧
      DiscoverImages.Images h s pre ms ∧
      DiscoverStrace.Trace b r.event e.trace ops ∧
      DiscoverTape.Matches ops (DiscoverPlan.render c s b ms (DiscoverSearch.attempts s need)) ∧
      DiscoverMemory.Agreement (DiscoverMemory.memory h s pre ms b) i b ∧
      SealLoop.Run o (v i) i b z t ∧ PhaseStop.finish i b PageModel.normal r t ∧
      DiscoverExit.Syscall i b t e n ∧
      ∀ site ∈ members i, site ≠ .app → Verified i b site ∧
        ∀ ws, Covered i b site ws → ∀ raw,
          Preserves i b site t.stores ws raw ↔
            Agree (image i site).raw raw (footprint (hi site) (base b site) t.stores ws) := by
  have cert := ((DiscoverExit.verify_iff v).mp accepted).1
  obtain ⟨i,o,t,sel,run,finish,enter⟩ := DiscoverExit.executed accepted event v
  obtain ⟨ms,ops,images,seen,matchOps,bytes⟩ := DiscoverClosed.memory cert sel
  refine ⟨cert,i,o,t,ms,ops,sel,images,seen,matchOps,bytes,run,finish,enter,?_⟩
  intro site active dso
  obtain ⟨_,_,⟨u,primary,names⟩,_,placed,_⟩ := cert
  have proof := DiscoverWindows.linked images primary names sel placed active dso
  exact ⟨proof, fun _ inside _ => proof.fetch_iff inside⟩

end AbiLean.DiscoverExecution
