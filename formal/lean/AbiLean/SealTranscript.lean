/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealText

/-!
# Joint agreement with stderr bytes, return counts and protection events

The numerical operations, directory layout, path strings and PID field
are supplied independently. Verify the entire suffix from version checks
or the final missing-dependency diagnostic to the last initialization line.
-/
namespace AbiLean.SealTranscript
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open RelayFiles (File)
open SealReceipt (code render extras)
open SealOffsets (Aligned Mark)
open SealText (Names Suffix)
open SealCertificate (Observed)
open PageModel (normal)

def verify (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat)
    (n : Names) (raw : Array UInt8) (ops : List SealOffsets.Op)
    (tokens : List String) (status : Nat) : Option (List Mark × Report) := do
  let (calls,r) ← SealAligned.verify h s pre b z raw ops tokens status
  let i ← SealDomain.parse h s pre b z
  let ev := SealScript.marks b i
  let external := (SealOffsets.protections ops).drop (SealReceipt.protections b ev).length
  if SealText.matchesLog raw n b ev calls external then some (calls,r) else none

theorem verify_iff {h : Host} {s : Search} {pre : Option File} {b : Bases}
    {z : Nat} {n : Names} {raw : Array UInt8} {ops : List SealOffsets.Op}
    {tokens : List String} {status : Nat} {calls : List Mark} {r : Report}
    (v : PhaseCheck.Policy) :
    verify h s pre b z n raw ops tokens status = some (calls,r) ↔
      Aligned raw ops calls ∧ Placed b ∧ ∃ ev tail,
        Observed v h s pre b z normal ev r ∧ ev.map (render b) = tokens ∧
        code r.event = some status ∧
        SealOffsets.protections ops = SealReceipt.protections b ev ++ tail ∧
        extras b r.event tail = true ∧ Suffix raw n b ev calls tail := by
  constructor
  · intro hit
    obtain ⟨⟨_,_⟩,aligned,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨i,parsed,hit⟩ := Option.bind_eq_some.mp hit
    obtain ⟨pass,eq⟩ := Option.ite_none_right_eq_some.mp hit
    cases Option.some.inj eq
    obtain ⟨bound,p,ev,tail,obs,labels,exit,matchOps,last⟩ :=
      (SealAligned.verify_iff v).mp aligned
    obtain ⟨es,run,visibleEq⟩ := obs
    obtain ⟨⟨j,other,log⟩,_⟩ := (SealCertificate.run_iff p).mp run
    cases Option.some.inj (other.symm.trans parsed)
    have same : SealScript.marks b i = ev := log.visible_eq.symm.trans visibleEq
    refine ⟨bound,p,ev,tail,⟨es,run,visibleEq⟩,labels,exit,matchOps,last,?_⟩
    rw [same,matchOps,List.drop_left] at pass
    exact SealText.matches_iff.mp pass
  · rintro ⟨bound,p,ev,tail,obs,labels,exit,matchOps,last,bytes⟩
    have aligned := (SealAligned.verify_iff v).mpr
      ⟨bound,p,ev,tail,obs,labels,exit,matchOps,last⟩
    obtain ⟨es,run,visibleEq⟩ := obs
    obtain ⟨⟨i,parsed,log⟩,_⟩ := (SealCertificate.run_iff p).mp run
    have same : SealScript.marks b i = ev := log.visible_eq.symm.trans visibleEq
    simp only [verify,aligned,bind,Option.some_bind,parsed,same,matchOps,List.drop_left,
      SealText.matches_iff.mpr bytes,if_true]

end AbiLean.SealTranscript
