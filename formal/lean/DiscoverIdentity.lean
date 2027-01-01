/- SPDX-License-Identifier: Apache-2.0 -/
import DiscoverAmbiguity
import DiscoverClosed
import DiscoverMismatch
import AbiLean.DiscoverContract
import AbiLean.DiscoverLimit

/-!
# Contracts that survive a fixed receipt and the missing file association

The two payloads also witness a sharp limit of transcript-only inference.
Even with the entire observed discovery plan, startup marks and exit
status, a measurement must distinguish the two files to determine the
client's pair. This statement is specific to the two possible inputs.
-/
namespace AbiLean.DiscoverIdentity
open DiscoverAmbiguity (old new path report collision)
open DiscoverCheck (Certified verify)
open DiscoverClosed (Realized)
open DiscoverFormat (Context)
open DiscoverTranscript (Evidence)
open DiscoverKinds (View)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open RelayFiles (File)
open AliasWitness (host)

variable {b : Bases} {z : Nat} {c : Context} {e : Evidence} {r : Report}

theorem changed {v j : PhaseCheck.Policy} {a : Context} {h : AliasFiles.Host}
    {s t : OwnerPath.Search} {pre post : Option File} {d : Bases}
    {u : Nat} {w : Report} {x y status : Nat} {f : Evidence}
    (before : Certified v c h s pre b z e r) (returned : r.event = .returned x y status)
    (after : Certified j a h t post d u f w) :
    ∃ i k : View, Realized v c h s pre b z i r ∧ Realized j a h t post d u k w ∧
      (DiscoverMismatch.encode i ≠ DiscoverMismatch.encode k ↔
        ∃ label ∈ DiscoverMismatch.catalog, DiscoverMismatch.Witness i k label ∧
          ∀ other, DiscoverMismatch.Witness i k other → label = other) := by
  obtain ⟨i,initial,first,_⟩ := DiscoverClosed.accept before
  obtain ⟨k,next,last,_⟩ := DiscoverClosed.accept after
  refine ⟨i,k,first,last,DiscoverMismatch.loss initial next ?_⟩
  obtain ⟨_,_,_,placed,_,_,obs⟩ := first
  rcases SealContract.success placed obs returned with ⟨_,eq⟩|⟨_,p,q,eq⟩
  · rw [SealAtlas.distinct.mp eq]
    trivial
  · rw [SealAtlas.distinct.mp eq]
    trivial

/-- No function of the evidence can recover even the truth of
"the old pair was preserved" on both inputs whenever this receipt passes. -/
theorem no_receipt_decision (valid : c.valid none = true) (placed : Placed b)
    (debug : z < 2^64) (ok : verify c host (path old) none b z e = some r) :
    ¬ ∃ judge : Evidence → Prop, ∀ f w,
      verify c host (path f) none b z e = some w →
        (judge e ↔ w.event = .returned 7 11 123) := by
  obtain ⟨rfl,next⟩ := DiscoverAmbiguity.accepted valid placed debug ok
  rintro ⟨judge,right⟩
  have yes := (right old _ ok).mpr rfl
  cases (right new _ next).mp yes

/-- A common typed observation is constructively inhabited, independently
of any trace capture. The error of a payload-blind decoder is unavoidable. -/
def Summary (c : Context) (b : Bases) (f : File) :=
  (DiscoverPlan.plan c host (path f) none b, c.names (path f),
    SealAtlas.encode .single, (123 : Nat))

theorem measure_iff {α : Type} [DecidableEq α] (measure : File → α)
    (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64) :
    (∃ decode : _ → α → Report,
      decode (Summary c b old) (measure old) = report 7 11 ∧
      decode (Summary c b new) (measure new) = report 6 27) ↔
    measure old ≠ measure new := by
  obtain ⟨_,_,names,⟨p,one,two⟩,_⟩ := collision valid placed debug
  constructor
  · rintro ⟨decode,a,g⟩ same
    have eq : Summary c b old = Summary c b new := by rw [Summary,Summary,names,one,two]
    rw [eq,same,g] at a
    cases a
  · intro diff
    exact ⟨fun _ a => if a = measure old then report 7 11 else report 6 27,
      if_pos rfl,if_neg (Ne.symm diff)⟩

set_option maxRecDepth 60000
set_option maxHeartbeats 30000000

/-- The low byte of the first of the two intentionally edited words
already separates this pair of ELF files. -/
theorem byte : old.2[8188]? = some 7 ∧ new.2[8188]? = some 6 := by
  have first : old.2[8188]? = some 7 := by decide +kernel
  have inside : 8188 < old.2.size := by decide +kernel
  refine ⟨first,?_⟩
  simp [new,DiscoverAmbiguity.change,AliasEdit.put,Array.getElem?_eq_getElem,
    Array.size_ofFn,inside,Array.getElem_ofFn]
  rfl

theorem enough (valid : c.valid none = true) (placed : Placed b) (debug : z < 2^64) :
    ∃ decode : _ → Option UInt8 → Report,
      decode (Summary c b old) old.2[8188]? = report 7 11 ∧
      decode (Summary c b new) new.2[8188]? = report 6 27 := by
  apply (measure_iff (fun f => f.2[8188]?) valid placed debug).mpr
  rw [byte.1,byte.2]
  decide

end AbiLean.DiscoverIdentity
