/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginMapping
import DiscoverExact

/-!
# From both backing objects to the same execution

Every selected DSO is covered, including executions that stop during
version checking or relocation. On return, the syscall witness is for
the same stores that determine the final read windows.
-/
namespace AbiLean.OriginClosed
open OriginReceipt
open OriginMapping (loads Backed Stable)
open OriginStore (Updates run empty script blocks backing)
open OwnerPlacement (Bases)
open OwnerPath (Search)
open AliasFiles (Host)
open RelayFiles (File)
open DiscoverFormat (Context need)
open DiscoverTranscript (Evidence)
open OwnerModel (Report)
open PhaseData (members image)
open DiscoverWindows (Preserves Covered Verified)
open LiveSpace (Site)

variable {c : Context} {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
  {e : Evidence} {cap : Capture} {r : Report} {v : PhaseCheck.Policy}

private theorem executed (ok : Accepted v c h s pre b z e cap r) :
    ∃ i o t, PhaseFiles.Selected h s pre b z (some i) ∧ SealLoop.Run o (v i) i b z t ∧
      PhaseStop.finish i b PageModel.normal r t ∧
      ∀ x y n, r.event = .returned x y n → DiscoverExit.Syscall i b t e n := by
  by_cases ret : ∃ x y n, r.event = .returned x y n
  · obtain ⟨x,y,n,event⟩ := ret
    obtain ⟨i,o,t,sel,loop,fin,fired⟩ := DiscoverExit.executed ok.previous event v
    refine ⟨i,o,t,sel,loop,fin,?_⟩
    intro a w m eq
    cases event.symm.trans eq
    exact fired
  · obtain ⟨cert,_,⟨f,hit⟩,_⟩ := ok
    obtain ⟨_,_,⟨u,primary,names⟩,_,_,_,_,_,⟨_,⟨inp,sel,_,_,_,calls⟩,_⟩,_⟩ := cert
    cases inp with
    | none =>
      cases sel with
      | absent main miss =>
        have key := congrArg AliasFiles.Base.need (main.unique primary)
        have failed := OwnerPath.select_iff.mpr miss
        have name : u.need = need := names.2.2.1
        rw [key,name,hit] at failed
        exact Option.noConfusion failed
    | some i =>
      obtain ⟨o,t,steps,_,fin⟩ := calls
      exact ⟨_,_,_,sel,steps,fin,fun x y n ev => False.elim (ret ⟨x,y,n,ev⟩)⟩

theorem through_stop (pass : verify c h s pre b z e cap = some r)
    (v : PhaseCheck.Policy) (before between : Updates) :
    ∃ i o t ms ops state,
      PhaseFiles.Selected h s pre b z (some i) ∧
      DiscoverImages.Images h s pre ms ∧ DiscoverStrace.Trace b r.event e.trace ops ∧
      DiscoverTape.Matches ops (DiscoverPlan.render c s b ms (DiscoverSearch.attempts s need)) ∧
      (DiscoverTape.effects ops).filter OriginPlan.keep =
        (OriginPlan.sites s pre).flatMap (OriginPlan.block c s b) ∧
      OriginTrace.Lines cap.pipe (e.trace.splitOn "\n") (rows c s pre b cap.keys)
        (cap.raw.splitOn "\n") ∧
      run (inventory cap.samples) empty (script (blocks (loads c s pre cap.keys)) before between)
        = some state ∧ Stable h s pre cap state ∧
      DiscoverMemory.Agreement (DiscoverMemory.memory h s pre ms b) i b ∧
      SealLoop.Run o (v i) i b z t ∧ PhaseStop.finish i b PageModel.normal r t ∧
      (∀ x y n, r.event = .returned x y n → DiscoverExit.Syscall i b t e n) ∧
      ∀ site ∈ members i, site ≠ .app → Verified i b site ∧
        ∃ j, (OriginPlan.sites s pre)[j]? = some site ∧
          ∀ suffix later, run (inventory cap.samples) state suffix = some later →
            ∀ id ∈ [2*j,2*j+1], ∃ raw, backing (inventory cap.samples) later id = some raw ∧
              raw = (image i site).raw ∧ ∀ ws, Covered i b site ws →
                Preserves i b site t.stores ws raw := by
  have ok := (verify_iff v).mp pass
  obtain ⟨i,o,t,sel,loop,stop,exit⟩ := executed ok
  obtain ⟨cert,_,⟨_,hit⟩,_,bound,lines⟩ := ok
  obtain ⟨ms,ops,images,trace,matchLog,agree⟩ := DiscoverClosed.memory cert sel
  obtain ⟨state,ran,stable⟩ := OriginMapping.realize bound c before between
  refine ⟨i,o,t,ms,ops,state,sel,images,trace,matchLog,OriginPlan.matched images hit matchLog,
    lines,ran,stable,agree,loop,stop,exit,?_⟩
  intro site active dso
  obtain ⟨_,_,⟨u,primary,names⟩,_,placed,_⟩ := cert
  have verified := DiscoverWindows.linked images primary names sel placed active dso
  obtain ⟨f,_,pick,_,_,profile⟩ := DiscoverMemory.source images primary names sel active dso
  have same : (image i site).raw = f.2 := by
    rcases profile with ⟨_,_,_,_,_,_,_,eq,_⟩ | ⟨_,_,_,_,_,_,_,eq,_⟩ <;> exact eq
  obtain ⟨j,idx⟩ := List.mem_iff_getElem?.mp ((OriginPlan.mem_iff h).mpr ⟨f,pick⟩)
  refine ⟨verified,j,idx,?_⟩
  intro suffix later more id either
  obtain ⟨g,_,chosen,_,_,_,_,_,_,a,d⟩ := stable.2 suffix later more j site idx
  cases Option.some.inj (pick.symm.trans chosen)
  refine ⟨f.2,?_,same.symm,?_⟩
  · simp only [List.mem_cons,List.not_mem_nil,or_false] at either
    rcases either with rfl | rfl
    · exact a
    · exact d
  · intro ws inside
    exact (verified.fetch_iff inside).mpr (by rw [same]; exact fun _ _ => rfl)

end AbiLean.OriginClosed
