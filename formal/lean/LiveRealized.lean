/- SPDX-License-Identifier: Apache-2.0 -/
import LiveBoundary
import LiveGuard
import OwnerRealized
import AbiLean.LiveCertificate

/-!
# Live table reads on the pinned ELF files

The proof applies to all permitted placements and schedules. The adjacent
control is checked in every mode with any shadowed file. Neither the
large tables nor the live memory functions are evaluated as native code.
-/
namespace AbiLean.LiveRealized
open LiveInstall (Order)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open OwnerWitness (dirs file choose request deployments)
open AliasWitness (host)
open PageModel (Mode modes normal)
open LiveCertificate (Execution)
set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

theorem accepted (a l t : OwnerWitness.Id) :
    LiveCertificate.allowed host (dirs a l) (file t) = true := by
  rw [LiveCertificate.allowed,OwnerWitness.client]
  change LiveRead.guard host (OwnerPath.select (dirs a l) request.need) (file t) = true
  rw [choose]
  exact LiveGuard.accepted _ _

theorem every {b : Bases} (placed : Placed b) (o : Order)
    {a l t : OwnerWitness.Id} {m : Mode} {r : Report} :
    Execution o host (dirs a l) (file t) m b r ↔
      OwnerCertificate.Execution host (dirs a l) (file t) m b r :=
  LiveCertificate.snapshot placed (accepted a l t)

theorem all_runs {b : Bases} (placed : Placed b) (o : Order)
    {a l t : OwnerWitness.Id} {rs : List Report} (mem : (a,l,t,rs) ∈ deployments) :
    LiveCertificate.Runs o host (dirs a l) (file t) b modes rs :=
  (LiveCertificate.rows placed (accepted a l t) modes rs).mpr (OwnerWitness.all_runs placed mem)

theorem no_detector {b : Bases} (placed : Placed b) (o : Order) :
    ¬ ∃ test : (Mode → Option AliasModel.Event) → Prop,
      ∀ a l t q x y, Execution o host (dirs a l) (file t) normal b
        ⟨some q,AliasModel.success x y⟩ →
        (test (OwnerWitness.hidden a l t) ↔ OwnerWitness.Shared b q) := by
  rintro ⟨test,exactly⟩
  exact OwnerWitness.no_detector placed
    ⟨test,fun a l t q x y run => exactly a l t q x y ((every placed o).mpr run)⟩

def boundary (late : Option RelayFiles.File) :=
  OwnerPath.two request.need (some LiveBoundary.file) late

theorem adjacent {b : Bases} (placed : Placed b) (o : Order) (late : Option RelayFiles.File)
    (m : Mode) : Execution o host (boundary late) none m b
      ⟨some ⟨false,false,12284,12284⟩,OwnerModel.run ⟨false,false,12284,12284⟩ 7 7 m⟩ := by
  have pick : OwnerPath.select (boundary late) request.need = some LiveBoundary.file :=
    OwnerPath.two_first rfl late
  have ok : LiveCertificate.allowed host (boundary late) none = true := by
    rw [LiveCertificate.allowed,OwnerWitness.client]
    change LiveRead.guard host (OwnerPath.select (boundary late) request.need) none = true
    rw [pick,LiveRead.guard,LiveGuard.client,LiveBoundary.safe]
    rfl
  apply (LiveCertificate.snapshot placed ok).mpr
  apply (OwnerCertificate.projection placed).mp
  simp only [OwnerSearch.inspect,OwnerWitness.client,bind,Option.some_bind,pick,
    OwnerModel.inspect,OwnerModel.offerOpt,LiveBoundary.facts,Option.map_some]
  rfl

theorem open_boundary {b : Bases} (placed : Placed b) (o : Order)
    (late : Option RelayFiles.File) :
    Execution o host (boundary late) none normal b
      ⟨some ⟨false,false,12284,12284⟩,.returned 7 7 119⟩ :=
  adjacent placed o late normal

#print axioms all_runs
#print axioms no_detector
#print axioms adjacent
#print axioms open_boundary
end AbiLean.LiveRealized
