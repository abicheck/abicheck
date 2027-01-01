/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverKinds
import AbiLean.DiscoverCheck

/-! The geometry of the pinned input bytes, checked independently of
the Linux experiment, including deployments that failed to load. -/
namespace AbiLean.DiscoverPinned
open AliasWitness (host)
open OwnerWitness (Id request file dirs)
open DiscoverImages (Images)
open DiscoverFormat (Context need)
open RelayFiles (File)

set_option maxRecDepth 60000
set_option maxHeartbeats 50000000

theorem need_eq : request.need = need := by decide +kernel

theorem readers : (DiscoverImages.read host.left true).isSome = true ∧
    (DiscoverImages.read host.right true).isSome = true := by decide +kernel

theorem files (i : Id) : (DiscoverImages.optional (file i)).isSome = true := by
  cases i <;> decide +kernel

theorem edge : (DiscoverImages.optional (some LiveBoundary.file)).isSome = true :=
  by decide +kernel

theorem names : SealNames.valid host = true := by decide +kernel

theorem mapped {a l j : Id} (t : Id) (hit : OwnerPath.select (dirs a l) request.need = file j) :
    ∃ ms, Images host (dirs a l) (file t) ms := by
  obtain ⟨left,ha⟩ := Option.isSome_iff_exists.mp readers.1
  obtain ⟨right,hb⟩ := Option.isSome_iff_exists.mp readers.2
  obtain ⟨d,hd⟩ := Option.isSome_iff_exists.mp (files j)
  obtain ⟨x,hx⟩ := Option.isSome_iff_exists.mp (files t)
  rw [need_eq] at hit
  exact ⟨⟨left,right,d,x⟩,DiscoverImages.read_iff.mp ha,DiscoverImages.read_iff.mp hb,
    ⟨_,OwnerPath.select_iff.mp hit,DiscoverImages.optional_iff.mp hd⟩,
    DiscoverImages.optional_iff.mp hx⟩

end AbiLean.DiscoverPinned
