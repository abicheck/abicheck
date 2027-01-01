/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedBreak
import AbiLean.TimedLoss
import LifetimeClosed

/-!
# From an accepted startup to a change during relocation

Keep the original cache fill and change one ordinary object's backing
between subsequent relocation steps. This statement concerns the
committed stores and stop. A data-only change can still change a reader
result while preserving the complete relocation tape.
-/
namespace AbiLean.TimedClosed
open OriginReceipt
open OwnerPath (Search)
open OwnerPlacement (Bases)
open AliasFiles (Host)
open RelayFiles (File)
open DiscoverFormat (Context)
open DiscoverTranscript (Evidence)
open OwnerModel (Report)
open PhaseData (members image)
open LifetimeWindows (Maps)
open LiveSpace (base hi)
open TimedMemory (Edits Target Fits view)
open TimedRefresh (bounded stable plan)
open TimedLoop (Run Infinite drive)
open TimedLoss (Witness find)
open OriginStore (Updates)

variable {c : Context} {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
  {e : Evidence} {cap : Capture} {r : Report}

theorem through_binding (pass : verify c h s pre b z e cap = some r)
    (v : PhaseCheck.Policy) (before between : Updates) :
    ∃ i o t,
      PhaseFiles.Selected h s pre b z (some i) ∧
      SealLoop.Run o (v i) i b z t ∧ PhaseStop.finish i b PageModel.normal r t ∧
      (∀ x y n, r.event = .returned x y n → DiscoverExit.Syscall i b t e n) ∧
      ∀ site ∈ members i, site ≠ .app →
        let d := Target.mk site (cap.keys site)
        let raw := (image i site).raw
        inventory cap.samples d.key = some raw ∧ Maps d.key raw (base b site) (hi site) ∧
        ∀ edits : Edits, Fits i d edits →
          let next := plan o (v i) i b z d edits
          let agrees := stable o (v i) i b z d edits
          let ws := t.reloc.writes
          let stop := t.reloc.stop
          ¬ Infinite next ∧
          (agrees = true ↔ ∀ n ≤ ws.length, PhaseData.Agrees i b (v i n)
            (view i b d t.setup edits (ws.take n))) ∧
          (agrees = false ↔ TimedBreak.Difference o (v i) i b z d edits) ∧
          ∃ ps result, Run next [] ps result ∧ drive next [] 9 = some ⟨ps,result⟩ ∧
            (agrees = true → ps = ws ∧ result = some stop) ∧
            ((ps ≠ ws ∨ result ≠ some stop) ↔
              ∃ j k, find next [] stop ws = some (j,k) ∧ Witness next stop [] ws j k ∧
                (∀ n l, Witness next stop [] ws n l → n = j ∧ l = k) ∧
                TimedBreak.Difference o (v i) i b z d edits ∧
                (∀ st, result = some st → k ≠ .unsupported)) := by
  obtain ⟨i,o,t,_,_,_,sel,_,_,_,_,_,_,_,baseRun,fin,exit,objects⟩ :=
    LifetimeClosed.through_stop pass v before between
  have safe := sel.safe ((verify_iff v).mp pass).1.projection.1
  refine ⟨i,o,t,sel,baseRun,fin,exit,?_⟩
  intro site active dso
  obtain ⟨verified,inv,mapped,_⟩ := objects site active dso
  refine ⟨inv,mapped,?_⟩
  intro edits _
  cases (SealLoop.run_iff safe).mp baseRun
  let d : Target := ⟨site,cap.keys site⟩
  let oracle := plan o (v i) i b z d edits
  let ref := (SealLoop.result o i b z).reloc
  have bound : TimedLoop.Bounded oracle 8 := bounded
  obtain ⟨ps,result,ran,done⟩ := TimedLoop.total (front := []) (n := 9) bound (by decide) (by decide)
  have same (h : stable o (v i) i b z d edits = true) :
      ps = ref.writes ∧ result = some ref.stop :=
    ran.unique (TimedRefresh.preserves safe dso active verified h)
  refine ⟨TimedLoop.terminates bound,TimedRefresh.stable_iff safe dso active verified,
    TimedBreak.difference_iff,_,_,ran,done,same,?_⟩
  constructor
  · intro loss
    obtain ⟨j,k,w⟩ := (TimedLoss.different ran).mp loss
    refine ⟨j,k,TimedLoss.found_iff.mpr w,w,fun _ _ other => TimedLoss.unique other w,?_,?_⟩
    · apply TimedBreak.difference_iff.mp
      apply Bool.eq_false_iff.mpr
      intro yes
      exact loss.elim (fun no => no (same yes).1) (fun no => no (same yes).2)
    · rintro st rfl
      exact TimedLoss.supported ran w
  · rintro ⟨j,k,_,w,_⟩
    exact (TimedLoss.different ran).mpr ⟨_,_,w⟩

end AbiLean.TimedClosed
