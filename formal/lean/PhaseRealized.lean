/- SPDX-License-Identifier: Apache-2.0 -/
import PhaseGuard
import LiveRealized
import AbiLean.PhaseCertificate

/-!
# Runtime adjustments for the pinned ELF inputs

No actual address, address ordering or scheduling policy is copied
from a receipt. The same statements hold throughout the allowed ranges.
-/
namespace AbiLean.PhaseRealized
open PhaseCertificate PhaseCheck
open OwnerPlacement (Bases Placed)
open OwnerPath (Search)
open OwnerModel (Report)
open OwnerWitness (dirs file choose request deployments)
open AliasWitness (host)
open RelayFiles (File)
open PageModel (Mode modes normal)
open LiveInstall (Order)
set_option maxHeartbeats 3000000
set_option maxRecDepth 60000

variable {b : Bases} {z : Nat} {s : Search} {pre : Option File} {m : Mode} {r : Report}

theorem guarded (old : OwnerCertificate.Execution host s pre m b r)
    (placed : Placed b) (debug : z < 2^64)
    (first : PhaseGuard.extraOK (OwnerPath.select s request.need) = true)
    (other : PhaseGuard.extraOK pre = true) :
    PhaseScope.Domain host s pre b z := by
  obtain ⟨u,c,main,pick,earlier⟩ := old
  have eq := Option.some.inj ((OwnerFiles.demand_iff.mpr ⟨u,main,rfl⟩).symm.trans
    OwnerWitness.client)
  rw [← eq] at first
  change PhaseGuard.extraOK (OwnerPath.select s u.need) = true at first
  rw [OwnerPath.select_iff.mpr pick] at first
  have valid := (OwnerFiles.domain_iff (m := m)).mpr
    ⟨r,(OwnerCertificate.selected_iff placed).mpr earlier⟩
  obtain ⟨u',same,needed,prior⟩ := valid
  cases main.unique same
  cases c with
  | none => exact ⟨_,.absent main pick prior⟩
  | some f =>
    obtain ⟨_,raw⟩ := needed f rfl
    cases pre with
    | none =>
      exact ⟨_,.single main pick rfl raw
        (PhaseFiles.guard_iff.mp (PhaseGuard.single main raw first placed debug))⟩
    | some g =>
      obtain ⟨_,obj⟩ := prior g rfl
      exact ⟨_,.dual main pick rfl raw obj
        (PhaseFiles.guard_iff.mp (PhaseGuard.dual main raw obj first other placed debug))⟩

theorem of_files (old : OwnerCertificate.Execution host s pre m b r)
    (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy)
    (first : PhaseGuard.extraOK (OwnerPath.select s request.need) = true)
    (other : PhaseGuard.extraOK pre = true) :
    Execution o v host s pre m b z r :=
  (snapshot placed (guarded old placed debug first other)).mpr old

theorem every (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy)
    {a l t : OwnerWitness.Id} :
    Execution o v host (dirs a l) (file t) m b z r ↔
    OwnerCertificate.Execution host (dirs a l) (file t) m b r := by
  constructor
  · exact fun run => (snapshot placed (admitted run)).mp run
  · intro old
    exact of_files old placed debug o v (by rw [choose]; exact PhaseGuard.every _)
      (PhaseGuard.every _)

theorem all_runs (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy)
    {a l t : OwnerWitness.Id} {rs : List Report} (mem : (a,l,t,rs) ∈ deployments) :
    Runs o v host (dirs a l) (file t) b z modes rs := by
  have old := OwnerWitness.all_runs placed mem
  suffices h : ∀ ms rs, OwnerCertificate.Runs host (dirs a l) (file t) b ms rs →
      Runs o v host (dirs a l) (file t) b z ms rs from h _ _ old
  intro ms
  induction ms with
  | nil => intro rs; cases rs <;> exact id
  | cons m ms ih =>
    intro rs
    cases rs with
    | nil => exact id
    | cons r rs =>
      rw [Runs,OwnerCertificate.Runs]
      exact fun h => ⟨(every placed debug o v).mpr h.1,ih _ h.2⟩

theorem no_detector (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy) :
    ¬ ∃ test : (Mode → Option AliasModel.Event) → Prop,
      ∀ a l t q x y, Execution o v host (dirs a l) (file t) normal b z
        ⟨some q,AliasModel.success x y⟩ →
        (test (OwnerWitness.hidden a l t) ↔ OwnerWitness.Shared b q) := by
  rintro ⟨test,exactly⟩
  exact OwnerWitness.no_detector placed
    ⟨test,fun a l t q x y run => exactly a l t q x y ((every placed debug o v).mpr run)⟩

theorem adjacent (placed : Placed b) (debug : z < 2^64) (o : Order) (v : Policy)
    (late : Option File) (m : Mode) :
    Execution o v host (LiveRealized.boundary late) none m b z
      ⟨some ⟨false,false,12284,12284⟩,OwnerModel.run ⟨false,false,12284,12284⟩ 7 7 m⟩ := by
  have old := LiveRealized.adjacent placed o late m
  apply of_files ((LiveCertificate.snapshot placed old.1).mp old) placed debug o v _ rfl
  have pick : OwnerPath.select (LiveRealized.boundary late) request.need = some LiveBoundary.file :=
    OwnerPath.two_first rfl late
  rw [pick]
  exact PhaseGuard.adjacent

#print axioms all_runs
#print axioms adjacent
#print axioms no_detector

end AbiLean.PhaseRealized
