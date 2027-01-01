/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerCPU
import AbiLean.OwnerInstall
import AbiLean.AliasReach

/-!
# Sharing and realizability with two data providers

Two equal offsets can denote different bytes when the winners differ.
Conversely, two winners in one image must agree on every shared byte.
The exact reachability result edits both ELF files before choosing the
load addresses or the physical relocation order.
-/
namespace AbiLean.OwnerJoint
open OwnerPlacement
open OwnerFiles (Leaf Preload Words)
open AliasFiles (Base Host Data Primary Supplied)
open AliasBytes (Joint)
open AliasModel (success)
open OwnerLink (Ready)
open OwnerCPU (Observed)
open PageModel (normal)
open RelayFiles (File)
open DataPlan (Patch)

def Compatible (a z : Bool) (p q x y : Nat) :=
  if a = z then Joint p 4 q 4 x y else x < 2^32 ∧ y < 2^32

instance (a z p q x y) : Decidable (Compatible a z p q x y) := by
  unfold Compatible
  infer_instance

/-- The linker's view and both relative pointer targets stay fixed. -/
structure Stable (before after : Data) : Prop where
  lib : after.lib = before.lib
  slot : after.slot = before.slot
  peer : after.peer = before.peer
  first : after.p = before.p
  second : after.q = before.q

def Realized (u : Base) (d t : Data) (a z : Bool) (x y : Nat) :=
  ∃ f g d' t', Supplied u f d' ∧ Preload u g t' ∧ Stable d d' ∧ Stable t t' ∧
    Ready u d' t' a z ∧ ∀ b, Placed b → ∀ ps, ps.Perm (patches u d' t' a z b) →
      OwnerInstall.Installed u d' t' b ps ∧ Observed u d' t' a z normal b ps (success x y)

variable {h : Host} {u : Base} {d t d' t' : Data} {f g : File}
  {a z : Bool} {b : Bases} {ps : List Patch} {p q i j x y v w cut cut' : Nat}

theorem address_iff (placed : Placed b) (hp : p < 16384) (hq : q < 16384) :
    origin b a+p = origin b z+q ↔ a = z ∧ p = q := by
  constructor
  · intro eq
    by_cases same : a = z
    · subst z
      exact ⟨rfl,Nat.add_left_cancel eq⟩
    · have sep := placed.apart same
      unfold DataMemory.Apart at sep
      omega
  · rintro ⟨rfl,rfl⟩
    rfl

theorem byte_iff (placed : Placed b) (hp : p+4 ≤ 16384) (hq : q+4 ≤ 16384)
    (hi : i < 4) (hj : j < 4) :
    origin b a+p+i = origin b z+q+j ↔ a = z ∧ p+i = q+j := by
  rw [Nat.add_assoc,Nat.add_assoc]
  exact address_iff placed (by omega) (by omega)

theorem physical_iff (placed : Placed b) (hp : p+4 ≤ 16384) (hq : q+4 ≤ 16384) :
    Joint (origin b a+p) 4 (origin b z+q) 4 x y ↔ Compatible a z p q x y := by
  unfold Compatible
  split
  · rename_i eq
    exact AliasBytes.relocate fun _ hi _ hj =>
      (byte_iff placed hp hq hi hj).trans (and_iff_right eq)
  · rename_i ne
    have sep := placed.apart ne
    unfold DataMemory.Apart at sep
    exact AliasBytes.separate (by unfold DataMemory.Apart; omega)

/-- The observed pair is read back from the installed byte map itself. -/
theorem physical_reads (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (patches u d t a z b))
    (wd : Words d x y) (wt : Words t v w) :
    let mem := memory u d t a z b ps
    DataMemory.load mem (origin b a+(pick d t a).p) 4 = some (if a then v else x) ∧
    DataMemory.load mem (origin b z+(pick d t z).q) 4 = some (if z then w else y) := by
  have vd := AliasPlacement.valid base file
  have vt := pre.1.valid base file
  have read (s : Bool) {r val : Nat} (lo : 8208 ≤ r) (hi : r+4 ≤ 16384)
      (ok : DataMemory.load (PageImage.byte (pick d t s).img) r 4 = some val) :
      DataMemory.load (memory u d t a z b ps) (origin b s+r) 4 = some val := by
    apply AliasBytes.from_bytes (AliasBytes.fits ok)
    intro k lt
    rw [operand placed vd vt perm s lo hi k lt,AliasBytes.byte_at ok lt]
  constructor
  · cases a
    · exact read false file.bounds.1 file.bounds.2.1 wd.1
    · exact read true pre.1.bounds.1 pre.1.bounds.2.1 wt.1
  · cases z
    · exact read false file.bounds.2.2.1 file.bounds.2.2.2 wd.2
    · exact read true pre.1.bounds.2.2.1 pre.1.bounds.2.2.2 wt.2

/-- In a split assignment, complete each unobserved word in its own
image. Those two words may themselves overlap the chosen windows. -/
theorem complete (ok : Compatible a z (pick d t a).p (pick d t z).q x y) :
    ∃ dx dy tx ty, Joint d.p 4 d.q 4 dx dy ∧ Joint t.p 4 t.q 4 tx ty ∧
      (if a then tx else dx) = x ∧ (if z then ty else dy) = y := by
  cases a <;> cases z
  · obtain ⟨_,spare⟩ := AliasReach.free_first t.p t.q (show 0 < 2^32 by decide)
    exact ⟨x,y,_,_,ok,spare,rfl,rfl⟩
  · change x < 2^32 ∧ y < 2^32 at ok
    obtain ⟨_,left⟩ := AliasReach.free_first d.p d.q ok.1
    obtain ⟨_,right⟩ := AliasReach.free_first t.q t.p ok.2
    exact ⟨_,_,_,_,left,right.symm,rfl,rfl⟩
  · change x < 2^32 ∧ y < 2^32 at ok
    obtain ⟨_,left⟩ := AliasReach.free_first t.p t.q ok.1
    obtain ⟨_,right⟩ := AliasReach.free_first d.q d.p ok.2
    exact ⟨_,_,_,_,right.symm,left,rfl,rfl⟩
  · obtain ⟨_,spare⟩ := AliasReach.free_first d.p d.q (show 0 < 2^32 by decide)
    exact ⟨_,_,x,y,spare,ok,rfl,rfl⟩

/-- The single-file edit lemma uses only a naming context, with no premise
that it is a parsed host. Set its expected basename to the preload's own
SONAME for this edit, then certify the result against the original host. -/
theorem replace_preload (pre : Preload u g t) (ed : AliasEdit.editable g.2 cut = true)
    (pair : Joint t.p 4 t.q 4 x y) :
    ∃ g' t', Preload u g' t' ∧ Stable t t' ∧ Words t' x y := by
  let ctx : Base := {u with a := {u.a with
    requirement := {u.a.requirement with owner := t.lib.name}}}
  obtain ⟨⟨img,prov⟩,name,need,first,second,names⟩ := pre
  have supplied : Supplied ctx g t := ⟨img,prov,name,rfl,names⟩
  obtain ⟨g',t',ok,lib,slot,peer,l,r,left,right⟩ := AliasEdit.replace supplied ed pair
  refine ⟨g',t',⟨OwnerFiles.leaf ok,?_,?_,?_,?_,ok.2.2.2.2⟩,
    ⟨lib,slot,peer,l,r⟩,left,right⟩
  · exact ok.2.2.1.trans ok.name.symm
  · simpa only [OwnerModel.facts,lib] using need
  · simpa only [OwnerModel.facts,lib] using first
  · simpa only [OwnerModel.facts,lib] using second

theorem Stable.ready (sd : Stable d d') (st : Stable t t') :
    Ready u d' t' a z ↔ Ready u d t a z := by
  have world : AliasLink.world u (some d') = AliasLink.world u (some d) := by
    simp [AliasLink.world,sd.lib]
  simp only [Ready,OwnerLink.Admitted,OwnerLink.requests,OwnerLink.targets,
    OwnerLink.writes,OwnerLink.prior,world,sd.slot,sd.peer,st.lib,st.slot,st.peer]

private theorem returned {route : OwnerModel.Route} {m : PageModel.Mode} {status : Nat}
    (obs : AliasModel.Event.returned x y status = OwnerModel.run route v w m) :
    x = v ∧ y = w := by
  unfold OwnerModel.run at obs
  split at obs
  · contradiction
  · cases obs
    exact ⟨rfl,rfl⟩
  · split at obs
    · split at obs
      · cases obs
        exact ⟨rfl,rfl⟩
      · contradiction
    · contradiction

/-- Necessity applies to any successful mode and needs no editable seed. -/
theorem necessary (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (placed : Placed b) (perm : ps.Perm (patches u d t a z b))
    {m : PageModel.Mode} {status : Nat}
    (obs : Observed u d t a z m b ps (.returned x y status)) :
    Compatible a z (pick d t a).p (pick d t z).q x y := by
  obtain ⟨_,_,wd⟩ := (OwnerFiles.leaf file).total
  obtain ⟨_,_,wt⟩ := pre.1.total
  have result := (OwnerCPU.observed_iff base file pre placed perm wd wt).mp obs
  obtain ⟨ex,ey⟩ := returned result
  have hp : (pick d t a).p+4 ≤ 16384 := by
    cases a
    · exact file.bounds.2.1
    · exact pre.1.bounds.2.1
  have hq : (pick d t z).q+4 ≤ 16384 := by
    cases z
    · exact file.bounds.2.2.2
    · exact pre.1.bounds.2.2.2
  rw [ex,ey,← physical_iff placed hp hq]
  exact ⟨_,physical_reads base file pre placed perm wd wt⟩

theorem realize (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ready : Ready u d t a z) (ed : AliasEdit.editable f.2 cut = true)
    (et : AliasEdit.editable g.2 cut' = true)
    (ok : Compatible a z (pick d t a).p (pick d t z).q x y) :
    Realized u d t a z x y := by
  obtain ⟨dx,dy,tx,ty,jd,jt,rfl,rfl⟩ := complete ok
  obtain ⟨f',d',provided,lib,slot,peer,l,r,v,w⟩ := AliasEdit.replace file ed jd
  obtain ⟨g',t',early,st,wt⟩ := replace_preload pre et jt
  have sd : Stable d d' := ⟨lib,slot,peer,l,r⟩
  have linked := (sd.ready st).mpr ready
  have ⟨_,_,_,first,second⟩ := (OwnerLink.ready_iff base provided early).mp linked
  refine ⟨f',g',d',t',provided,early,sd,st,linked,?_⟩
  intro b placed ps perm
  constructor
  · rw [OwnerInstall.install_iff base provided early,first,second]
    exact ⟨linked,perm⟩
  · exact (OwnerCPU.observed_iff base provided early placed perm
      (show Words d' dx dy from ⟨v,w⟩) wt).mpr rfl

theorem realized_iff (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ready : Ready u d t a z) (ed : AliasEdit.editable f.2 cut = true)
    (et : AliasEdit.editable g.2 cut' = true) :
    Realized u d t a z x y ↔ Compatible a z (pick d t a).p (pick d t z).q x y := by
  refine ⟨?_,realize base file pre ready ed et⟩
  rintro ⟨f',g',d',t',provided,early,sd,st,_,all⟩
  obtain ⟨b,placed⟩ := possible
  have pair := necessary base provided early placed (.refl _) (all b placed _ (.refl _)).2
  have fst : (pick d' t' a).p = (pick d t a).p := by
    cases a
    · exact sd.first
    · exact st.first
  have snd : (pick d' t' z).q = (pick d t z).q := by
    cases z
    · exact sd.second
    · exact st.second
  rwa [fst,snd] at pair

/-- A different winning image contributes four independent bytes even
when the numerical offsets and the two segment layouts are identical. -/
def width (a z : Bool) (p q : Nat) :=
  if a = z then 4 + min 4 (AliasCount.distance p q) else 8

def Exact (u : Base) (d t : Data) (a z : Bool) (n : Nat) :=
  (∃ pairs : List (Nat × Nat), pairs.Nodup ∧ pairs.length = n ∧
    ∀ x y, (x,y) ∈ pairs ↔ Realized u d t a z x y) ∧
  ∀ pairs : List (Nat × Nat), (∀ x y, Realized u d t a z x y → (x,y) ∈ pairs) →
    n ≤ pairs.length

/-- For counting alone, place the second window immediately after the
first when its bytes come from a separate provider. -/
theorem compact :
    Joint p 4 (if a = z then q else p+4) 4 x y ↔ Compatible a z p q x y := by
  unfold Compatible
  split
  · rfl
  · exact AliasBytes.separate (.inl (Nat.le_refl _))

theorem exact_count (base : Primary h u) (file : Supplied u f d) (pre : Preload u g t)
    (ready : Ready u d t a z) (ed : AliasEdit.editable f.2 cut = true)
    (et : AliasEdit.editable g.2 cut' = true) :
    Exact u d t a z (2^(8*width a z (pick d t a).p (pick d t z).q)) := by
  let l := (pick d t a).p
  let r := (pick d t z).q
  let s := if a = z then r else l+4
  have reach (i j : Nat) : Joint l 4 s 4 i j ↔ Realized u d t a z i j :=
    compact.trans (realized_iff base file pre ready ed et).symm
  have size : (AliasCount.catalog l 4 s 4).length = 2^(8*width a z l r) := by
    rw [AliasCount.word_count]
    unfold s width
    split
    · rfl
    · rw [show AliasCount.distance l (l+4) = 4 by unfold AliasCount.distance; omega]
      rfl
  refine ⟨⟨_,AliasCount.distinct l 4 s 4,size,fun i j => AliasCount.mem_iff.trans (reach i j)⟩,?_⟩
  intro pairs full
  change 2^(8*width a z l r) ≤ pairs.length
  rw [← size,AliasCount.length]
  exact AliasCount.lower (fun i j joint => full i j ((reach i j).mp joint))

end AbiLean.OwnerJoint
