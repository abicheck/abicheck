/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerSources

/-!
# From a successful execution back to each winning image

The two sources are selected in one scope on one path. A byte difference
between returns can therefore be checked directly at the two mapped
locations, including aliases and zero-fill. The source image itself is
not identified by a SONAME or a relative offset alone.
-/
namespace AbiLean.OwnerOrigin
open OwnerCertificate (Execution)
open AliasFiles (Base Data Primary Supplied Host)
open OwnerFiles (Preload)
open OwnerPlacement (Placed Bases pick origin)
open OwnerModel (Route Report)
open OwnerPath (Search Chosen)
open AliasModel (Event success)
open PageModel (Mode normal)
open PageImage (byte)
open DataMemory (load)
open RelayFiles (File)

inductive Winners (h : Host) (s : Search) (pre : Option File) : Route → Data → Data → Prop
  | plain {u f d} (base : Primary h u) (found : Chosen s u.need (some f))
      (single : pre = none) (file : Supplied u f d) (bound : AliasLink.Bound u d) :
      Winners h s pre ⟨false,false,d.p,d.q⟩ d d
  | interposed {u f g d t a z} (base : Primary h u) (found : Chosen s u.need (some f))
      (loaded : pre = some g) (file : Supplied u f d) (extra : Preload u g t)
      (bound : OwnerLink.Ready u d t a z) :
      Winners h s pre (OwnerDual.route d t a z) (pick d t a) (pick d t z)

variable {h : Host} {s : Search} {pre : Option File} {b : Bases}
  {m : Mode} {r : Report} {x y status : Nat} {l v : Data} {q : Route}

theorem Winners.layout (w : Winners h s pre q l v) :
    q.p = l.p ∧ q.q = v.q ∧ q.p + 4 ≤ 16384 ∧ q.q + 4 ≤ 16384 ∧
      (q.a = q.z → l = v) := by
  cases w with
  | plain _ _ _ file => exact ⟨rfl,rfl,file.bounds.2.1,file.bounds.2.2.2,fun _ => rfl⟩
  | @interposed _ _ _ _ _ a z _ _ _ file extra _ =>
    cases a <;> cases z <;> simp [OwnerDual.route,pick,file.bounds.2.1,
      file.bounds.2.2.2,extra.1.bounds.2.1,extra.1.bounds.2.2.2]

theorem Winners.address (w : Winners h s pre q l v) (placed : Placed b) :
    origin b q.a + l.p = origin b q.z + v.q ↔ q.a = q.z ∧ q.p = q.q := by
  obtain ⟨a,z,p,t,_⟩ := w.layout
  rw [← a,← z,OwnerJoint.address_iff placed (by omega) (by omega)]

private theorem values {i j : Nat} {r : Route}
    (eq : Event.returned x y status = OwnerModel.run r i j m) :
    x = i ∧ y = j := by
  unfold OwnerModel.run at eq
  split at eq
  · contradiction
  · cases eq; exact ⟨rfl,rfl⟩
  · split at eq
    · split at eq
      · cases eq; exact ⟨rfl,rfl⟩
      · contradiction
    · contradiction

theorem sources (placed : Placed b) (run : Execution h s pre m b r)
    (returned : r.event = .returned x y status) :
    ∃ q l v, r.route = some q ∧ Winners h s pre q l v ∧
      load (byte l.img) l.p 4 = some x ∧ load (byte v.img) v.q 4 = some y := by
  obtain ⟨u,c,base,found,hit⟩ := run
  cases hit with
  | absent => contradiction
  | @single u' f d e host eq no file call =>
    cases base.unique host
    subst c
    have event : e = .returned x y status := by cases e <;> exact returned
    subst e
    have seen := (AliasCertificate.projection placed.1).mp call
    cases seen with
    | ran base' present file' bound access =>
      cases base.unique base'
      cases Option.some.inj present
      cases file.unique file'
      cases access with
      | returned _ _ left _ right =>
        exact ⟨_,_,_,rfl,.plain base found no file bound,left,right⟩
  | @dual u' f g d t r' host eq loaded file p trace =>
    cases base.unique host
    subst c
    rcases trace with ⟨_,rfl⟩ | ⟨_,rfl⟩ | ⟨_,rfl⟩ | ⟨a,z,ps,ok,inst,path,obs⟩
    · contradiction
    · contradiction
    · contradiction
    obtain ⟨_,_,wd⟩ := (OwnerFiles.leaf file).total
    obtain ⟨_,_,wt⟩ := p.1.total
    have perm := ((OwnerInstall.install_iff base file p).mp inst).2
    obtain ⟨_,_,_,rfl,rfl⟩ := (OwnerLink.ready_iff base file p).mp ok
    have got := (OwnerCPU.observed_iff base file p placed perm wd wt).mp obs
    obtain ⟨rfl,rfl⟩ := values (returned.symm.trans got)
    refine ⟨_,_,_,path,.interposed base found loaded file p ok,?_,?_⟩
    · cases OwnerLink.left u t
      · exact wd.1
      · exact wt.1
    · cases OwnerLink.right u t
      · exact wd.2
      · exact wt.2

theorem pair_bytes (placed : Placed b) (run : Execution h s pre m b r)
    (returned : r.event = .returned x y status) :
    ∃ q l v, r.route = some q ∧ Winners h s pre q l v ∧
      (∀ i < 4, byte l.img (l.p+i) = (DataMemory.encode x 4)[i]?) ∧
      (∀ i < 4, byte v.img (v.q+i) = (DataMemory.encode y 4)[i]?) := by
  obtain ⟨_,_,_,path,win,left,right⟩ := sources placed run returned
  exact ⟨_,_,_,path,win,fun _ => AliasBytes.byte_at left,fun _ => AliasBytes.byte_at right⟩

theorem compatible (placed : Placed b) (run : Execution h s pre m b r)
    (returned : r.event = .returned x y status) :
    ∃ q, r.route = some q ∧ OwnerJoint.Compatible q.a q.z q.p q.q x y := by
  obtain ⟨q,l,v,path,win,left,right⟩ := sources placed run returned
  obtain ⟨a,z,_,_,same⟩ := win.layout
  refine ⟨q,path,?_⟩
  rw [OwnerJoint.Compatible,a,z]
  split
  · rename_i shared
    cases same shared
    exact ⟨_,left,right⟩
  · exact ⟨AliasBytes.fits left,AliasBytes.fits right⟩

end AbiLean.OwnerOrigin
