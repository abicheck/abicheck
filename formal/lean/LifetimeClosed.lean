/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeWindows
import OriginClosed

/-!
# From accepted origin evidence to post-relocation dependence

The sealed and ordinary-file models share one baseline. The latter
permits counterfactual changes only *after* the established stores.
This does not give a write capability on a sealed file.
-/
namespace AbiLean.LifetimeClosed
open OriginReceipt
open OriginMapping (loads Stable)
open OriginStore (Updates run empty script blocks backing)
open OwnerPlacement (Bases)
open OwnerPath (Search)
open AliasFiles (Host)
open RelayFiles (File)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)
open OwnerModel (Report)
open PhaseData (members image)
open DiscoverWindows (Covered Verified)
open LiveSpace (base hi)
open LifetimeWindows (Maps Matches)
open LifetimeFootprint (required)

variable {c : Context} {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
  {e : Evidence} {cap : Capture} {r : Report}

theorem through_stop (pass : verify c h s pre b z e cap = some r)
    (v : PhaseCheck.Policy) (before between : Updates) :
    ∃ i o t ms ops state,
      PhaseFiles.Selected h s pre b z (some i) ∧
      DiscoverImages.Images h s pre ms ∧ DiscoverStrace.Trace b r.event e.trace ops ∧
      DiscoverTape.Matches ops (DiscoverPlan.render c s b ms (DiscoverSearch.attempts s need)) ∧
      OriginTrace.Lines cap.pipe (e.trace.splitOn "\n") (rows c s pre b cap.keys)
        (cap.raw.splitOn "\n") ∧
      run (inventory cap.samples) empty (script (blocks (loads c s pre cap.keys)) before between)
        = some state ∧ Stable h s pre cap state ∧
      DiscoverMemory.Agreement (DiscoverMemory.memory h s pre ms b) i b ∧
      SealLoop.Run o (v i) i b z t ∧ PhaseStop.finish i b PageModel.normal r t ∧
      (∀ x y n, r.event = .returned x y n → DiscoverExit.Syscall i b t e n) ∧
      ∀ site ∈ members i, site ≠ .app →
        let raw := (image i site).raw
        let key := cap.keys site
        Verified i b site ∧ inventory cap.samples key = some raw ∧
        Maps key raw (base b site) (hi site) ∧
        ∀ ws, Covered i b site ws →
          let offsets := required (base b site) t.stores ws
          DiscoverFootprint.Fits raw offsets ∧
          (∀ fs, Matches i b site key t.stores ws fs ↔
            ∀ j ∈ offsets, fs key j = raw[j]?.getD 0) ∧
          (∀ tests : List Nat, (∀ fs, (∀ j ∈ tests, fs key j = raw[j]?.getD 0) →
            Matches i b site key t.stores ws fs) ↔ offsets ⊆ tests) := by
  have ok := (verify_iff v).mp pass
  have placed := ok.1.projection.1
  obtain ⟨i,o,t,ms,ops,state,sel,images,trace,tape,_,lines,ran,stable,agree,loop,stop,exit,all⟩ :=
    OriginClosed.through_stop pass v before between
  refine ⟨i,o,t,ms,ops,state,sel,images,trace,tape,lines,ran,stable,agree,loop,stop,exit,?_⟩
  intro site active dso
  obtain ⟨verified,j,idx,future⟩ := all site active dso
  have nil : run (inventory cap.samples) state [] = some state := rfl
  obtain ⟨f,_,pick,_,_,_,_,_,_,first,_⟩ := stable.2 [] state nil j site idx
  obtain ⟨g,chosen,inv⟩ := ok.2.2.2.2.1 site (List.mem_of_getElem? idx)
  cases Option.some.inj (pick.symm.trans chosen)
  obtain ⟨raw,read,same,_⟩ := future [] state nil (2*j) (by simp)
  have eq := (Option.some.inj (first.symm.trans read)).trans same
  refine ⟨verified,inv.trans (congrArg some eq),LifetimeWindows.maps verified placed dso _,?_⟩
  intro ws inside
  refine ⟨?_,LifetimeWindows.windows_iff verified placed dso inside _ _,
    LifetimeWindows.minimum verified placed dso inside _ _⟩
  have span := verified.span inside
  intro j hit
  exact DiscoverFootprint.profile_fits verified.profile span t.stores j
    ((DiscoverFootprint.mem_iff span).mpr (LifetimeFootprint.earlier hit))

end AbiLean.LifetimeClosed
