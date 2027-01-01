/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveTrace

/-!
# Images and tables used at each object at relocation time

The table reads below use link addresses from a cache populated at
startup. An active object gets a fresh decode, while a skipped object
keeps its earlier result. The dependency and instruction frame stays
fixed. No relocation plan is part of the cache.
-/
namespace AbiLean.PhaseData
open AliasFiles (Host Base Data Primary Supplied)
open LiveSpace (Site base)
open LiveSlices (Window Agree Available)
open LiveTags (get Embedded)
open LiveMap (Maps)
open OwnerFiles (Preload)
open OwnerPlacement (Bases Placed)
open DataMemory (Memory)
open DataPlan (Patch)
open RelayFiles (File)

structure Inputs where
  u : Base
  d : Data
  extra : Option Data

def members (x : Inputs) : List Site :=
  [.app,.left,.right,.owner] ++ if x.extra.isSome then [.extra] else []

def image (x : Inputs) : Site → GnuImage.Image
  | .app => x.u.app
  | .left => x.u.left
  | .right => x.u.right
  | .owner => x.d.img
  | .extra => (x.extra.getD x.d).img

def body (x : Inputs) (s : Site) : List Window :=
  match s with
  | .app => LiveSlices.client (image x s)
  | .left | .right => LiveSlices.reader (image x s)
  | .owner | .extra => LiveSlices.owner (image x s)

def initial (x : Inputs) (b : Bases) : Memory :=
  match x.extra with
  | none => LiveMap.single x.u x.d b.toBases
  | some t => OwnerPlacement.initial x.u x.d t b

def tape (x : Inputs) (b : Bases) :=
  match x.extra with
  | none => LivePlan.single x.u x.d b
  | some t => LivePlan.dual x.u x.d t b

structure Valid (x : Inputs) : Prop where
  primary : ∃ h, Primary h x.u
  supplied : ∃ f, Supplied x.u f x.d
  loaded : ∀ t, x.extra = some t → ∃ g, Preload x.u g t

variable {x : Inputs} {b : Bases} {s : Site} {h : Host} {u : Base}
  {f g : File} {d t : Data} {m : Memory}

theorem single (a : Primary h u) (c : Supplied u f d) : Valid ⟨u,d,none⟩ :=
  ⟨⟨_,a⟩,⟨_,c⟩,by simp⟩

theorem dual (a : Primary h u) (c : Supplied u f d) (p : Preload u g t) :
    Valid ⟨u,d,some t⟩ :=
  ⟨⟨_,a⟩,⟨_,c⟩,by intro v eq; cases eq; exact ⟨_,p⟩⟩

theorem nodup (x : Inputs) : (members x).Nodup := by
  unfold members
  split <;> decide

theorem Valid.mapped (v : Valid x) (placed : Placed b) (mem : s ∈ members x) :
    Maps (initial x b) (image x s) (base b s) := by
  rcases x with ⟨u,d,_|t⟩
  · obtain ⟨⟨_,a⟩,⟨_,c⟩,_⟩ := v
    have maps := LiveMap.single_maps a c placed.1
    cases s
    · intro addr n bs; exact maps.app
    · intro addr n bs; exact maps.left
    · intro addr n bs; exact maps.right
    · intro addr n bs; exact maps.owner
    · simp [members] at mem
  · obtain ⟨⟨_,a⟩,⟨_,c⟩,extra⟩ := v
    obtain ⟨_,p⟩ := extra t rfl
    obtain ⟨maps,more⟩ := LiveMap.dual_maps a c p placed
    cases s
    · intro addr n bs; exact maps.app
    · intro addr n bs; exact maps.left
    · intro addr n bs; exact maps.right
    · intro addr n bs; exact maps.owner
    · intro addr n bs; exact more

theorem Valid.tables (v : Valid x) (mem : s ∈ members x) :
    Embedded (image x s) ∧ Available (image x s) (body x s) := by
  obtain ⟨⟨_,ap,c,_,lp,a,_,rp,r,_⟩,⟨_,file⟩,earlier⟩ := v
  cases s
  · exact ⟨LiveTags.ordinary ap,LiveSlices.client_ok c⟩
  · exact ⟨LiveTags.ordinary lp,LiveSlices.reader_ok a⟩
  · exact ⟨LiveTags.ordinary rp,LiveSlices.reader_ok r⟩
  · exact ⟨LiveTags.leaf file.1,LiveSlices.owner_ok file.2.1⟩
  · cases hit : x.extra with
    | none => simp [members,hit] at mem
    | some t =>
      obtain ⟨_,p⟩ := earlier t hit
      simp only [image,body,hit,Option.getD_some]
      exact ⟨LiveTags.leaf p.1.1,LiveSlices.owner_ok p.1.2⟩

theorem Valid.fits (v : Valid x) (b : Bases) (o : LiveInstall.Order) :
    LiveLayout.Fits x.u b (o.plan (tape x b)).writes := by
  apply LiveLayout.Fits.perm _ (o.permutation _)
  obtain ⟨⟨_,a⟩,⟨_,c⟩,earlier⟩ := v
  unfold tape
  split
  · exact (LiveLayout.single _ _ _).subset (LivePlan.single_sub a c b)
  · rename_i t hit
    obtain ⟨_,p⟩ := earlier t hit
    exact (LiveLayout.dual _ _ _ _ _ _).subset (LivePlan.dual_sub a c p b)

def refresh (x : Inputs) (b : Bases) (active : Site → Bool) (m : Memory) :
    Option Inputs := do
  let u := x.u
  let c := if active .app then LiveSlices.clientData u.app (get m 0) else some u.client
  let c ← c
  let a := if active .left then LiveSlices.readerData u.left (get m b.left) else some u.a
  let a ← a
  let z := if active .right then LiveSlices.readerData u.right (get m b.right) else some u.b
  let z ← z
  let [sa] := a.lib.symbols | none
  let [sz] := z.lib.symbols | none
  let d := if active .owner then LiveSlices.ownerData x.d.img (get m b.owner) else some x.d
  let d ← d
  let et : Option (Option Data) := match x.extra with
    | none => some none
    | some r =>
      if active .extra then some <$> LiveSlices.ownerData r.img (get m b.extra)
      else some (some r)
  let t ← et
  return ⟨{u with client := c, a := a, symA := sa, b := z, symB := sz},d,t⟩

def Agrees (x : Inputs) (b : Bases) (active : Site → Bool) (m : Memory) :=
  ∀ s ∈ members x, active s = true → Agree (image x s) (get m (base b s)) (body x s)

theorem refresh_eq (v : Valid x) {active : Site → Bool} (agree : Agrees x b active m) :
    refresh x b active m = some x := by
  obtain ⟨⟨_,_,c,_,_,a,sa,_,r,sr,_⟩,⟨_,file⟩,earlier⟩ := v
  have client : (if active .app then LiveSlices.clientData x.u.app (get m 0)
      else some x.u.client) = some x.u.client := by
    split
    · exact LiveSlices.client_again c (agree .app (by simp [members]) ‹_›)
    · rfl
  have left : (if active .left then LiveSlices.readerData x.u.left (get m b.left)
      else some x.u.a) = some x.u.a := by
    split
    · exact LiveSlices.reader_again a (agree .left (by simp [members]) ‹_›)
    · rfl
  have right : (if active .right then LiveSlices.readerData x.u.right (get m b.right)
      else some x.u.b) = some x.u.b := by
    split
    · exact LiveSlices.reader_again r (agree .right (by simp [members]) ‹_›)
    · rfl
  have data : (if active .owner then LiveSlices.ownerData x.d.img (get m b.owner)
      else some x.d) = some x.d := by
    split
    · exact LiveSlices.owner_again file.2.1 (agree .owner (by simp [members]) ‹_›)
    · rfl
  simp only [refresh,client,left,right,data,bind,Option.some_bind,sa,sr]
  cases ht : x.extra with
  | none => exact congrArg (fun t => some (Inputs.mk x.u x.d t)) ht.symm
  | some t =>
    obtain ⟨_,pre⟩ := earlier t ht
    by_cases read : active .extra = true
    · have eq := agree .extra (by simp [members,ht]) read
      simp only [image,body,base,ht,Option.getD_some] at eq
      simp only [if_pos read,LiveSlices.owner_again pre.1.2 eq,Option.map_some]
      exact congrArg (fun r => some (Inputs.mk x.u x.d r)) ht.symm
    · simp only [if_neg read]
      exact congrArg (fun r => some (Inputs.mk x.u x.d r)) ht.symm

end AbiLean.PhaseData
