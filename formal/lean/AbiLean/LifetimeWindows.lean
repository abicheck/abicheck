/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeFootprint
import AbiLean.LifetimeRules

/-!
# A selected DSO as a private mapping

Project one DSO into an empty space. The single pathname and descriptor
below are local names. The object key and raw file are supplied by the
origin proof. All valuations other than this one file are immaterial.
-/
namespace AbiLean.LifetimeWindows
open LifetimeVM (State Atom Action Files peek)
open LifetimePatches (replay)
open LifetimeOverlay (Loaded later)
open LifetimeFootprint (required stable)
open GnuImage (Raw)
open DiscoverWindows (Verified Covered)
open DiscoverFootprint (EqualReads)
open LiveSpace (Site hi base)
open LiveSlices (Window)
open LiveConflict (Needed)
open PhaseData (Inputs image initial)
open OwnerPlacement (Bases Placed)
open DataPlan (Patch applyAll)

def value (key : Nat) (raw : Raw) : Atom → UInt8
  | .initial k i => if k = key then raw[i]?.getD 0 else 0
  | .input _ => 0

def lengths (key : Nat) (raw : Raw) : LifetimeVM.Sizes :=
  fun k => if k = key then raw.size else 0

def seed (key : Nat) (raw : Raw) : State UInt8 :=
  {LifetimeVM.initial (value key raw) with
    handles := ⟨LifetimeHandles.put (fun _ => none) 0 (some key),
      LifetimeHandles.put (fun _ => none) 3 (some ⟨0,key⟩),1⟩}

def script (key bias size : Nat) : List Action :=
  [.handle (.publish 0 key),.handle (.acquire 0 3),.map 3 bias size 0,
    .map 3 (bias+4096) (size-4096) 0]

def mapped (key : Nat) (raw : Raw) (bias size : Nat) :=
  Loaded (seed key raw) ⟨0,key⟩ bias size

def Maps (key : Nat) (raw : Raw) (bias size : Nat) :=
  LifetimeRules.Run (lengths key raw) (value key raw) (LifetimeVM.initial (value key raw))
    (script key bias size) (mapped key raw bias size)

def Matches (i : Inputs) (b : Bases) (site : Site) (key : Nat)
    (ps : List Patch) (ws : List Window) (fs : Files UInt8) :=
  let t := replay (mapped key (image i site).raw (base b site) (hi site)) ps
  EqualReads (applyAll (initial i b) ps) (peek (later t fs)) ws

variable {i : Inputs} {b : Bases} {site : Site} {ws : List Window}

theorem maps (v : Verified i b site) (placed : Placed b) (dso : site ≠ .app) (key : Nat) :
    Maps key (image i site).raw (base b site) (hi site) := by
  obtain ⟨large,_,small,fit⟩ := v.profile.bounds
  have reg := LifetimeOverlay.region placed dso
  have pos : 0 < lengths key (image i site).raw key := by simp [lengths]; omega
  refine .cons (.handle (.publish 0 key)) (.cons (.handle (.acquire (key := key) rfl rfl)) ?_)
  exact .cons (.map (r := ⟨0,key⟩) rfl reg.1 rfl (by omega) pos)
    (.cons (.map (r := ⟨0,key⟩) rfl (LifetimeOverlay.overlay reg) rfl (by omega) pos) (.nil _))

theorem snapshot (key : Nat) (raw : Raw) :
    LifetimeOverlay.Snapshot (seed key raw) ⟨0,key⟩ raw := by
  intro j x h
  simp [seed,LifetimeVM.initial,value,h]

theorem windows_iff (v : Verified i b site) (placed : Placed b) (dso : site ≠ .app)
    (inside : Covered i b site ws) (key : Nat) (ps : List Patch) (fs : Files UInt8) :
    Matches i b site key ps ws fs ↔
      ∀ j ∈ required (base b site) ps ws, fs key j = (image i site).raw[j]?.getD 0 := by
  have span := v.span inside
  have reg := LifetimeOverlay.region placed dso
  let t := replay (mapped key (image i site).raw (base b site) (hi site)) ps
  let m := DiscoverFootprint.final (image i site).raw (DiscoverMemory.exec site)
    (hi site) (base b site) ps
  have bytes (a : Nat) (need : Needed ws a) : peek t a = m a :=
    LifetimeOverlay.same reg (span a need) v.profile (snapshot key _) ps
  have full := DiscoverFootprint.present span (DiscoverFootprint.profile_fits v.profile span ps)
    (DiscoverMemory.exec site)
  have eq : Matches i b site key ps ws fs ↔ stable t ws fs := by
    constructor
    · rintro good a need
      rw [bytes a need]
      obtain ⟨w,mem,lo,hi⟩ := need
      obtain ⟨bs,ok⟩ := full w mem
      have other := (good w mem).symm.trans ((v.replay inside ps w mem).trans ok)
      obtain ⟨len,left⟩ := LiveMap.fetch_iff.mp other
      have right := (LiveMap.fetch_iff.mp ok).2
      have bound : a-w.start < bs.length := by omega
      have same := (left _ bound).trans (right _ bound).symm
      rwa [Nat.add_sub_cancel' lo] at same
    · intro same w hit
      apply (v.replay inside ps w hit).trans
      apply LiveMap.fetch_congr
      intro j lt
      have need : Needed ws (w.start+j) := ⟨w,hit,by omega,by omega⟩
      exact ((same _ need).trans (bytes _ need)).symm
  rw [eq]
  simpa only [seed,LifetimeVM.initial,value,if_true] using
    LifetimeFootprint.stable_iff reg span (seed key (image i site).raw) ⟨0,key⟩ ps fs

theorem minimum (v : Verified i b site) (placed : Placed b) (dso : site ≠ .app)
    (inside : Covered i b site ws) (key : Nat) (ps : List Patch) (tests : List Nat) :
    (∀ fs, (∀ j ∈ tests, fs key j = (image i site).raw[j]?.getD 0) →
      Matches i b site key ps ws fs) ↔ required (base b site) ps ws ⊆ tests := by
  simp only [windows_iff v placed dso inside]
  have minimal := LifetimeFootprint.minimum (LifetimeOverlay.region placed dso) (v.span inside)
    (seed key (image i site).raw) ⟨0,key⟩ ps tests
  simp only [LifetimeFootprint.stable_iff (LifetimeOverlay.region placed dso) (v.span inside),
    seed,LifetimeVM.initial,value,if_true] at minimal
  exact minimal

end AbiLean.LifetimeWindows
