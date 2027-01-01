/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerOrigin
import AbiLean.OwnerLoss

/-!
# What a changed-word witness asserts about the two files

The diagnostic can be computed from ordinary observations. Its byte
index agrees with a comparison at the two selected mapped addresses.
In particular, field B requires agreement of all four bytes of A.
-/
namespace AbiLean.OwnerLocal
open OwnerOrigin (Winners sources)
open OwnerCertificate (Execution)
open OwnerPlacement (Bases Placed)
open OwnerLoss (Witness witness_iff)
open AliasContract (Changed changed_iff)
open OwnerPath (Search)
open OwnerModel (Report)
open AliasFiles (Host)
open RelayFiles (File)
open PageImage (byte)
open PageModel (Mode)

variable {h h' : Host} {s t : Search} {pre post : Option File}
  {a b : Bases} {m n : Mode} {r v : Report} {x y z w e e' : Nat}

theorem fields (p : Placed a) (q : Placed b)
    (old : Execution h s pre m a r) (previous : r.event = .returned x y e)
    (now : Execution h' t post n b v) (current : v.event = .returned z w e') :
    ∃ i l u j d f, r.route = some i ∧ v.route = some j ∧
      Winners h s pre i l u ∧ Winners h' t post j d f ∧
      (∀ k, Witness h' t post n x y (.fieldA k) ↔ Changed l l.p d d.p k) ∧
      (∀ k, Witness h' t post n x y (.fieldB k) ↔
        (∀ n < 4, byte l.img (l.p+n) = byte d.img (d.p+n)) ∧ Changed u u.q f f.q k) := by
  obtain ⟨_,_,_,path,past,ax,by'⟩ := sources p old previous
  obtain ⟨_,_,_,path',present,az,bw⟩ := sources q now current
  refine ⟨_,_,_,_,_,_,path,path',past,present,?_,?_⟩
  · intro k
    rw [witness_iff q now,current,changed_iff ax az]
    rfl
  · intro k
    rw [witness_iff q now,current,← DataBytes.load_eq_iff ax az,changed_iff by' bw]
    rfl

end AbiLean.OwnerLocal
