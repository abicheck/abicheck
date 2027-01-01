/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverCheck
import AbiLean.SealContract

/-!
# Loss of client observations between two certified receipts

Different paths, bases, placements, process IDs and hidden order policies
are allowed. Both receipts must agree with one unchanged client and its
two readers. Rejection of either receipt does not certify a loss.
-/
namespace AbiLean.DiscoverContract
open DiscoverCheck (Certified)
open DiscoverFormat (Context)
open DiscoverTranscript (Evidence)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerPlacement (Bases)
open OwnerModel (Report)
open RelayFiles (File)
open PhaseCheck (Policy)
open SealCertificate (Execution)
open OwnerLoss (Witness ExitWitness)
open PageModel (normal)

variable {v j : Policy} {a c : Context} {h : Host} {s t : Search} {pre post : Option File}
  {b d : Bases} {z u x y status : Nat} {e f : Evidence} {r w : Report}

theorem execution (ok : Certified v c h s pre b z e r) :
    Execution v h s pre b z normal r := by
  obtain ⟨_,_,_,_,_,ev,_,_,obs,_⟩ := ok
  exact ⟨ev,obs⟩

theorem only (ok : Certified v c h s pre b z e r) :
    Execution j h s pre b z normal w ↔ w = r := by
  obtain ⟨placed,_,_,_,result⟩ := ok.projection
  rw [SealCertificate.erase_iff placed (SealContract.domain (execution ok)),result]
  exact Option.some.injEq _ _ |>.to_iff.trans eq_comm

theorem pair_loss (old : Certified v a h s pre b z e r)
    (returned : r.event = .returned x y status) (next : Certified j c h t post d u f w) :
    w.event ≠ .returned x y status ↔
      ∃ k ∈ AliasContract.catalog, Witness h t post normal x y k ∧
        ∀ l, Witness h t post normal x y l → k = l := by
  rw [← SealContract.pair_loss old.projection.1 next.projection.1 j
    (m := normal) (execution old) returned (SealContract.domain (execution next))]
  simp [only next]

theorem exit_loss (old : Certified v a h s pre b z e r)
    (returned : r.event = .returned x y status) (next : Certified j c h t post d u f w) :
    (¬ ∃ p q, w.event = .returned p q status) ↔
      ∃ k ∈ AliasExit.catalog, ExitWitness h t post normal x y k ∧
        ∀ l, ExitWitness h t post normal x y l → k = l := by
  rw [← SealContract.exit_loss old.projection.1 next.projection.1 j
    (m := normal) (execution old) returned (SealContract.domain (execution next))]
  simp [only next]

end AbiLean.DiscoverContract
