/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealReceipt
import AbiLean.SealOffsets

/-! Joint check of diagnostic boundaries, syscall ranges and visible
startup tokens. The semantic interpretation of individual lines is
supplied by the adapter. The total byte count and all mprotect offsets
are derived from the numerical stream of syscall results. -/
namespace AbiLean.SealAligned
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open RelayFiles (File)
open SealReceipt (code render extras)
open SealOffsets (Aligned Mark)

def verify (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat)
    (raw : Array UInt8) (ops : List SealOffsets.Op) (tokens : List String) (status : Nat) :
    Option (List Mark × Report) := do
  let calls ← SealOffsets.align raw ops
  let r ← SealReceipt.verify h s pre b z tokens status (calls.map Prod.snd)
  return (calls,r)

theorem verify_iff {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
    {raw : Array UInt8} {ops : List SealOffsets.Op} {tokens : List String} {status : Nat}
    {calls : List Mark} {r : Report} (v : PhaseCheck.Policy) :
    verify h s pre b z raw ops tokens status = some (calls,r) ↔
      Aligned raw ops calls ∧ Placed b ∧ ∃ ev tail,
        SealCertificate.Observed v h s pre b z PageModel.normal ev r ∧
        ev.map (render b) = tokens ∧ code r.event = some status ∧
        SealOffsets.protections ops = SealReceipt.protections b ev ++ tail ∧
        extras b r.event tail = true := by
  constructor
  · intro hit
    obtain ⟨_,aligned,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨_,report,eq⟩ := Option.bind_eq_some.mp hit
    obtain ⟨rfl,rfl⟩ := Prod.mk.inj (Option.some.inj eq)
    have off := SealOffsets.align_iff.mp aligned
    rw [off.calls] at report
    exact ⟨off,(SealReceipt.verify_iff v).mp report⟩
  · rintro ⟨off,run⟩
    simp only [verify,SealOffsets.align_iff.mpr off,bind,Option.some_bind,off.calls,
      (SealReceipt.verify_iff v).mpr run]
    rfl

end AbiLean.SealAligned
