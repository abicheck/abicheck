/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerCertificate
import AbiLean.OwnerProbes
import AbiLean.OwnerJoint

/-! Range and provenance of a return. A physical byte comes from the
winning object for that request, even when two addends coincide. -/
namespace AbiLean.OwnerSources
open AliasModel (Event Rejected success)
open OwnerPlacement
open OwnerModel
open OwnerFiles
open OwnerCertificate (Execution)
open AliasFiles (Host Base Data Primary Supplied)
open OwnerPath (Search)
open PageModel (Mode normal)
open PageRead (Denial)
open RelayFiles (File)

inductive Valid : Event → Prop
  | reject {e} (bad : Rejected e) : Valid e
  | slot (why : Denial) : Valid (.first 7 8192 0 why)
  | first (addr k : Nat) (why : Denial) (lt : k < 4) : Valid (.first 10 addr k why)
  | second (x addr k : Nat) (why : Denial) (lt : k < 4) : Valid (.second x 10 addr k why)
  | returned (x y : Nat) (a : x < 2^32) (b : y < 2^32) : Valid (success x y)

variable {h : Host} {s : Search} {pre : Option File} {m : Mode} {b : Bases} {r : Report}
  {x y v w : Nat} {d t : Data} {f g : File}

def Fits (l : Offer) := l.x < 2^32 ∧ l.y < 2^32

private theorem sized {c : Option File} {o : Option Offer} (ok : offerOpt c = some o) :
    ∀ l, o = some l → Fits l := by
  rintro l rfl
  cases c with
  | none => simp [offerOpt] at ok
  | some f =>
    obtain ⟨_,eq,same⟩ := Option.map_eq_some.mp ok
    cases Option.some.inj same
    obtain ⟨_,_,_,_,⟨a,b⟩,rfl⟩ := offer_iff.mp eq
    exact ⟨AliasBytes.fits a,AliasBytes.fits b⟩

private theorem legal (s : Route) (a : x < 2^32) (b : y < 2^32) (m : Mode) :
    Valid (run s x y m) := by
  obtain ⟨p,q⟩ := m
  cases p with
  | some r => exact .slot r
  | none =>
    cases q with
    | none => exact .returned _ _ a b
    | some r =>
      simp only [run]
      split
      · split
        · exact .returned _ _ a b
        · exact .second _ _ _ r (by omega)
      · exact .first _ _ r (by omega)

private theorem resolved {l v : Offer} (req : Demand) (a z : Bool)
    (hl : Fits l) (hv : Fits v) (m : Mode) : Valid (resolve req l v a z m).event := by
  unfold resolve
  split
  · exact .reject trivial
  split
  · exact .reject trivial
  split
  · exact .reject trivial
  exact legal _ (by split; exact hv.1; exact hl.1) (by split; exact hv.2; exact hl.2) _

theorem valid (placed : Placed b) (run : Execution h s pre m b r) : Valid r.event := by
  obtain ⟨_,_,_,_,hit⟩ := OwnerSearch.inspect_iff.mp
    ((OwnerCertificate.projection placed).mpr run)
  obtain ⟨req,_,hit⟩ := Option.bind_eq_some.mp hit
  obtain ⟨l,a,hit⟩ := Option.bind_eq_some.mp hit
  obtain ⟨v,z,hit⟩ := Option.bind_eq_some.mp hit
  cases v <;> cases l <;> simp only [evaluate] at hit
  all_goals repeat' first | split at hit | contradiction
  all_goals cases Option.some.inj hit
  all_goals first | exact .reject trivial |
    exact resolved req _ _ (sized a _ rfl) (sized z _ rfl) m |
    exact resolved req false false (sized a _ rfl) (sized a _ rfl) m

end AbiLean.OwnerSources
