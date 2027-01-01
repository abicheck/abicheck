/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageExecution

/-!
# Refinement of the original data profile

The original files have a file-backed operand and the original deployment
does not change page permissions. The new observer retains the failure
stage and both returns. Names of failed requests are fixed by the host.
-/
namespace AbiLean.PageRefinement
open DataFiles (Host Base Data Primary)
open PageModel (Seen Domain normal policy Event)
open RelayFiles (File)

def retain : DataFiles.Event → Event
  | .dependency _ => .dependency
  | .version .. => .version
  | .symbol .. => .symbol
  | .returned x y => .ran (.returned x y (NeededMachine.result x y % 256))

variable {h : Host} {c : Option File} {e : DataFiles.Event} {v : Event}

theorem admitted (old : DataAgreement.Domain h c) : Domain h c := by
  obtain ⟨u,host,files⟩ := old
  refine ⟨u,host,?_⟩
  intro f eq
  obtain ⟨d,file⟩ := files f eq
  exact ⟨d,PageFiles.of_data file⟩

theorem preserves (old : DataAgreement.Seen h c e) : Seen h c normal (retain e) := by
  cases old with
  | dependency base absent => exact .dependency base rfl absent
  | version base file failed => exact .version base rfl (PageFiles.of_data file) failed
  | symbol base file failed => exact .symbol base rfl (PageFiles.of_data file) failed
  | returned base file linked first second =>
    have supplied := PageFiles.of_data file
    exact .ran base rfl supplied linked
      (.returned rfl (by intro k _; simp [policy,normal]) (supplied.1.word first) second)

theorem check (old : DataFiles.inspect h c = some e) :
    PageModel.inspect h c normal = some (retain e) :=
  (preserves (DataAgreement.inspect_iff.mp old)).checked

theorem reflects (dom : DataAgreement.Domain h c) :
    Seen h c normal v ↔ ∃ e, DataAgreement.Seen h c e ∧ retain e = v := by
  constructor
  · intro obs
    obtain ⟨e,old⟩ := dom.total
    exact ⟨e,old,(preserves old).unique obs⟩
  · rintro ⟨_,old,rfl⟩
    exact preserves old

theorem run {x y status : Nat} {b : DataPlacement.Bases} (placed : PagePlacement.Placed b)
    (dom : DataAgreement.Domain h c) :
    PageExecution.Runs h c normal b (.returned x y status) ↔
      DataRun.Runs h c b x y status := by
  have original : DataPlacement.Placed b := by
    obtain ⟨code,bias,hi,sep,sep'⟩ := placed
    exact ⟨code,bias,by omega,by omega,by omega⟩
  rw [PageExecution.runs_iff placed,DataRun.runs_iff original,PageModel.inspect_iff,reflects dom]
  constructor
  · rintro ⟨ev,old,eq⟩
    cases ev <;> simp only [retain,Event.ran.injEq,PageCPU.Outcome.returned.injEq] at eq <;> try contradiction
    obtain ⟨rfl,rfl,rfl⟩ := eq
    exact ⟨old.checked,rfl⟩
  · rintro ⟨a,rfl⟩
    exact ⟨_,DataAgreement.inspect_iff.mp a,rfl⟩

end AbiLean.PageRefinement
