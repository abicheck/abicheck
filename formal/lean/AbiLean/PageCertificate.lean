/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageExecution
import AbiLean.PageAlternatives
import AbiLean.PageExit

/-!
# Replacement at independent old and new placements

State the contracts directly over graph refusal and the placed machine.
A rejected file is outside the comparison. For an admitted installation
a missing dependency is a modeled refusal, and a blocked read is a
machine outcome after successful binding.
-/
namespace AbiLean.PageCertificate
open PageModel (Event Seen Mode Domain inspect inspect_iff)
open DataFiles (Host Primary)
open RelayFiles (File)
open PageFiles (Supplied)
open PageExecution (Runs runs_iff)
open PagePlacement (Placed)
open DataPlacement (Bases)
open PageAlternatives (May Includes)
open DataLink (world)
open NeededMachine (result)

def Execution (h : Host) (c : Option File) (m : Mode) (b : Bases) : Event → Prop
  | .dependency => ∃ u, Primary h u ∧ c = none ∧
      RelayLink.Failure (world u none) .dependency
  | .version => ∃ u f d, Primary h u ∧ c = some f ∧ Supplied u f d ∧
      RelayLink.Failure (world u (some d)) .versionAdmission
  | .symbol => ∃ u f d, Primary h u ∧ c = some f ∧ Supplied u f d ∧
      RelayLink.Failure (world u (some d)) .name
  | .ran o => Runs h c m b o

def Installed (h : Host) (c : Option File) (b : Bases) :=
  ∃ u f d ps, Primary h u ∧ c = some f ∧ Supplied u f d ∧ DataRun.Install u d b ps

def Possible (h : Host) (c : Option File) (e : Event) :=
  ∃ m b, Placed b ∧ Execution h c m b e

variable {h : Host} {old c : Option File} {before m : Mode} {e : Event}
  {a b : Bases} {x y s : Nat}

theorem execution_iff (ok : Placed b) : Execution h c m b e ↔ Seen h c m e := by
  cases e with
  | dependency =>
    exact ⟨fun ⟨_,base,absent,fail⟩ => .dependency base absent fail,
      fun obs => by cases obs; exact ⟨_,by assumption,by assumption,by assumption⟩⟩
  | version =>
    constructor
    · rintro ⟨_,_,_,base,present,file,fail⟩
      exact .version base present file fail
    · intro obs
      cases obs with
      | version base present file fail => exact ⟨_,_,_,base,present,file,fail⟩
  | symbol =>
    constructor
    · rintro ⟨_,_,_,base,present,file,fail⟩
      exact .symbol base present file fail
    · intro obs
      cases obs with
      | symbol base present file fail => exact ⟨_,_,_,base,present,file,fail⟩
  | ran => exact (runs_iff ok).trans inspect_iff

theorem coverage (b : Bases) (ok : Placed b) (m : Mode) :
    Domain h c ↔ ∃ e, Execution h c m b e ∧ ∀ t, Execution h c m b t → e = t := by
  constructor
  · intro dom
    obtain ⟨e,obs⟩ := dom.total m
    exact ⟨e,(execution_iff ok).mpr obs,fun _ hit => obs.unique ((execution_iff ok).mp hit)⟩
  · rintro ⟨_,obs,_⟩
    exact PageModel.domain_iff.mpr ⟨_,((execution_iff ok).mp obs).checked⟩

theorem possible_iff : Possible h c e ↔ May h c e := by
  obtain ⟨b,ok⟩ := PagePlacement.possible
  exact ⟨fun ⟨m,_,placed,run⟩ => ⟨m,(execution_iff placed).mp run⟩,
    fun ⟨m,obs⟩ => ⟨m,b,ok,(execution_iff ok).mpr obs⟩⟩

theorem inclusion_loss (dom : Domain h c) :
    ¬ (∀ ev, Possible h old ev → Possible h c ev) ↔
      ∃ t ∈ PageModel.modes, PageAlternatives.Lost h old c t := by
  simp only [possible_iff]
  exact PageAlternatives.loss dom

theorem binding (ok : Placed b) (obs : Execution h c m b e) :
    ¬ Installed h c b ↔ PageModes.Rejected e := by
  have seen := (execution_iff ok).mp obs
  constructor
  · intro no
    cases seen with
    | ran base present file linked _ =>
      exact False.elim (no ⟨_,_,_,_,base,present,file,(PageFiles.install_iff base file).mpr
        ⟨linked,.refl _⟩⟩)
    | _ => simp [PageModes.Rejected]
  · rintro bad ⟨_,_,_,_,base,present,file,install⟩
    obtain ⟨o,access⟩ := PageModel.access_exists base file m
    have link := ((PageFiles.install_iff base file).mp install).1
    cases seen.unique (.ran base present file link access)
    simp [PageModes.Rejected] at bad

private theorem prior (p : Placed a) (run : Runs h old before a (.returned x y s)) :
    PageContract.Keeps h old PageModel.normal x y ∧ s = result x y % 256 := by
  have seen := inspect_iff.mp ((runs_iff p).mp run)
  have status := (PageBound.returns ⟨old,before,seen⟩).2
  rw [status] at seen
  exact ⟨PageExit.normal_of_success seen,status⟩

theorem pair_loss (p : Placed a) (q : Placed b) (run : Runs h old before a (.returned x y s))
    (dom : Domain h c) :
    ¬ Runs h c m b (.returned x y s) ↔
      ∃ k ∈ PageContract.catalog, PageContract.Witness h old c m k ∧
        ∀ l, PageContract.Witness h old c m l → k = l := by
  obtain ⟨working,rfl⟩ := prior p run
  rw [runs_iff q,inspect_iff]
  refine (PageContract.loss working dom).trans ?_
  exact ⟨fun ⟨k,mem,w⟩ => ⟨k,mem,w,fun _ => PageContract.unique working dom w⟩,
    fun ⟨k,mem,w,_⟩ => ⟨k,mem,w⟩⟩

theorem exit_loss (p : Placed a) (q : Placed b) (run : Runs h old before a (.returned x y s))
    (dom : Domain h c) :
    ¬ (∃ v w, Runs h c m b (.returned v w s)) ↔
      ∃ k ∈ PageExit.catalog, PageExit.Witness h old c m k ∧
        ∀ l, PageExit.Witness h old c m l → k = l := by
  obtain ⟨working,rfl⟩ := prior p run
  simp only [runs_iff q,inspect_iff]
  refine (PageExit.loss working dom).trans ?_
  exact ⟨fun ⟨k,mem,w⟩ => ⟨k,mem,w,fun _ => PageExit.unique working dom w⟩,
    fun ⟨k,mem,w,_⟩ => ⟨k,mem,w⟩⟩

end AbiLean.PageCertificate
