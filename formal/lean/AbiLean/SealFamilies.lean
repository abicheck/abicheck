/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealProjection
import AbiLean.SealMismatch

/-! Arbitrary alternatives for the same executable. A finite subfamily
preserves every predicate of the visible marks, for both existential
and universal quantification. Choosing representatives may require
information about the entire family. -/
namespace AbiLean.SealFamilies
open SealProjection (Deployment Seen)
open SealScript (Mark)
open SealMismatch (Ready Witness catalog)
open SealAtlas (encode)
open AliasFiles (Host)

abbrev Family := Deployment → Prop
abbrev Trace := List Mark

def May (h : Host) (f : Family) (P : Trace → Prop) :=
  ∃ d, f d ∧ ∃ e, Seen h d e ∧ P e

def Must (h : Host) (f : Family) (P : Trace → Prop) :=
  ∀ d, f d → ∀ e, Seen h d e → P e

def Admitted (h : Host) (f : Family) :=
  (∃ d, f d) ∧ ∀ d, f d → OwnerPlacement.Placed d.bases ∧
    SealDomain.Domain h d.search d.prior d.bases d.debug

variable {h : Host} {f g : Family} {k : SealAtlas.Kind}

theorem total (ok : Admitted h f) (mem : f d) : ∃ ev, Seen h d ev := by
  obtain ⟨p,dom⟩ := ok.2 _ mem
  obtain ⟨ev,r,a,_⟩ := (SealCertificate.coverage p d.policy d.mode).mp dom
  exact ⟨ev,p,r,a⟩

theorem reduce (h : Host) (f : Family) :
    ∃ ds : List Deployment, ds.length ≤ 10 ∧ (∀ d ∈ ds, f d) ∧
      ∀ P, (May h f P ↔ May h (· ∈ ds) P) ∧ (Must h f P ↔ Must h (· ∈ ds) P) := by
  obtain ⟨ds,size,sub,all⟩ := SealProjection.cover h f
  refine ⟨ds,size,sub,fun P => ⟨⟨?_,?_⟩,⟨?_,?_⟩⟩⟩
  · rintro ⟨d,mem,e,hit,yes⟩
    obtain ⟨c,inside,obs⟩ := (all e).mp ⟨d,mem,hit⟩
    exact ⟨c,inside,e,obs,yes⟩
  · rintro ⟨d,mem,e,hit,yes⟩
    exact ⟨d,sub d mem,e,hit,yes⟩
  · exact fun must d mem => must d (sub d mem)
  · intro must d mem e hit
    obtain ⟨c,inside,obs⟩ := (all e).mp ⟨d,mem,hit⟩
    exact must c inside e obs

def Loses (h : Host) (k : SealAtlas.Kind) (d : Deployment) :=
  ∃ e, Seen h d e ∧ ∃ c ∈ catalog, Witness (encode k) e c ∧
    ∀ l, Witness (encode k) e l → c = l

theorem local_iff (ready : Ready k) (hit : Seen h d e) :
    Loses h k d ↔ e ≠ encode k := by
  constructor
  · rintro ⟨other,seen,_,_,w,_⟩
    rw [SealProjection.only d hit seen]
    exact Ne.symm w.ne
  · intro neq
    obtain ⟨p,r,obs⟩ := hit
    obtain ⟨a,_,rfl⟩ := List.mem_map.mp (SealProjection.upper p obs)
    exact ⟨_,⟨p,r,obs⟩,(SealMismatch.loss ready).mp (Ne.symm neq)⟩

/-- If a formerly guaranteed pattern is still possible in some deployments,
one new first difference is enough to invalidate the guarantee. -/
theorem guarantee (ready : Ready k) (ok : Admitted h g) :
    ¬ Must h g (· = encode k) ↔ ∃ d, g d ∧ Loses h k d := by
  constructor
  · intro bad
    obtain ⟨d,mem,other⟩ := Classical.not_forall.mp bad |>.imp fun _ => Classical.not_imp.mp
    obtain ⟨e,failure⟩ := Classical.not_forall.mp other
    obtain ⟨hit,neq⟩ := Classical.not_imp.mp failure
    exact ⟨d,mem,(local_iff ready hit).mpr neq⟩
  · rintro ⟨d,mem,lost⟩ must
    obtain ⟨e,hit⟩ := total ok mem
    exact (local_iff ready hit).mp lost (must d mem e hit)

theorem possibility (ready : Ready k) (ok : Admitted h g) :
    ¬ May h g (· = encode k) ↔ ∀ d, g d → Loses h k d := by
  constructor
  · intro lost d mem
    obtain ⟨e,hit⟩ := total ok mem
    exact (local_iff ready hit).mpr fun eq => lost ⟨d,mem,e,hit,eq⟩
  · rintro all ⟨d,mem,e,hit,eq⟩
    exact (local_iff ready hit).mp (all d mem) eq

end AbiLean.SealFamilies
