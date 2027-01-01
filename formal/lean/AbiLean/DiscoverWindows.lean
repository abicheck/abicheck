/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverMemory
import AbiLean.DiscoverFootprint

/-!
# Exact source checks for a selected DSO

The baseline is the placed memory of the relocation machine. A candidate
supplies raw bytes for just one DSO with the mapping, observed windows
and ordered writes fixed. Only addresses in that DSO's PT_LOAD ranges
are compared. This is not a claim that parsing another ELF file would
select the same layout, bindings or relocation writes.
-/
namespace AbiLean.DiscoverWindows
open AliasFiles (Host Base Primary)
open OwnerPath (Search)
open RelayFiles (File)
open OwnerPlacement (Bases Placed)
open PhaseData (Inputs members image initial)
open PhaseFiles (Selected)
open LiveSpace (Site base hi)
open DiscoverImages (Maps Images)
open DiscoverMemory (exec)
open DiscoverFootprint (Inside EqualReads Agree footprint final)
open LiveConflict (Needed)
open LiveSlices (Window)
open DataPlan (Patch applyAll)
open GnuImage (Raw)
open LiveMap (fetch)

/-- Absolute windows may overlap, repeat or be empty. -/
def Covered (x : Inputs) (b : Bases) (r : Site) (ws : List Window) :=
  ∀ a, Needed ws a → ∃ p ∈ (image x r).loads, ∃ k < p.memsz, a = base b r+p.va+k

def segments (x : Inputs) (b : Bases) (r : Site) : List Window :=
  (image x r).loads.map fun p => ⟨base b r+p.va,p.memsz⟩

def Preserves (x : Inputs) (b : Bases) (r : Site) (ps : List Patch)
    (ws : List Window) (y : Raw) :=
  EqualReads (applyAll (initial x b) ps) (final y (exec r) (hi r) (base b r) ps) ws

structure Verified (x : Inputs) (b : Bases) (r : Site) : Prop where
  profile : DiscoverOverlay.Profile (image x r).raw (exec r) (hi r)
  sizes : ∀ p ∈ (image x r).loads, p.filesz = p.memsz
  byte : ∀ p ∈ (image x r).loads, ∀ k < p.memsz,
    DiscoverOverlay.byte (image x r).raw (exec r) (hi r) (base b r) (base b r+p.va+k) =
      initial x b (base b r+p.va+k) ∧ initial x b (base b r+p.va+k) ≠ none

variable {h : Host} {s : Search} {u : Base} {pre : Option File} {ms : Maps}
  {b : Bases} {z : Nat} {x : Inputs} {r : Site} {ps : List Patch}
  {ws : List Window} {y : Raw}

theorem linked (images : Images h s pre ms) (primary : Primary h u)
    (names : SealNames.Matches u) (sel : Selected h s pre b z (some x))
    (placed : Placed b) (active : r ∈ members x) (dso : r ≠ .app) : Verified x b r := by
  obtain ⟨f,m,pick,found,ok,pr⟩ := DiscoverMemory.source images primary names sel active dso
  have size : m.size = hi r := by
    rw [ok.2.1]
    cases r <;> first | rfl | contradiction
  have parsed : (image x r).raw = f.2 ∧
      (image x r).loads = GnuImage.select (GnuImage.headers f.2) 1 := by
    rcases pr with ⟨_,_,_,_,loads,_,_,eq,pair,_⟩ | ⟨_,_,_,_,loads,_,_,eq,pair,_⟩ <;>
      exact ⟨eq,pair.trans loads.symm⟩
  constructor
  · rw [parsed.1,← size]
    exact ok.2.2
  · intro p hit
    exact ok.2.2.no_bss (parsed.2 ▸ hit)
  · intro p hit k lt
    obtain ⟨g,n,pick',found',_,fit,eq,src⟩ :=
      DiscoverMemory.projected images primary names sel placed active dso hit lt
    cases Option.some.inj (pick.symm.trans pick')
    cases Option.some.inj (found.symm.trans found')
    rw [parsed.1,← size,eq,src,Array.getElem?_eq_getElem fit]
    exact ⟨rfl,Option.some_ne_none _⟩

theorem covered (x : Inputs) (b : Bases) (r : Site) : Covered x b r (segments x b r) := by
  rintro a ⟨w,mem,lo,upper⟩
  obtain ⟨p,hit,rfl⟩ := List.mem_map.mp mem
  dsimp only at lo upper
  exact ⟨p,hit,a-(base b r+p.va),by omega,by omega⟩

theorem Verified.span (v : Verified x b r) (inside : Covered x b r ws) :
    Inside (hi r) (base b r) (Needed ws) := by
  intro a need
  obtain ⟨p,hit,k,lt,rfl⟩ := inside a need
  obtain ⟨eq,nonempty⟩ := v.byte p hit k lt
  apply (v.profile.span _ _).mp
  rwa [eq]

theorem Verified.replay (v : Verified x b r) (inside : Covered x b r ws)
    (ps : List Patch) : Preserves x b r ps ws (image x r).raw := by
  intro w member
  apply LiveMap.fetch_congr
  intro j lt
  have need : Needed ws (w.start+j) := ⟨w,member,by omega,by omega⟩
  obtain ⟨p,hit,k,small,addr⟩ := inside _ need
  unfold final
  rcases PageOrder.last_or_away ps (w.start+j) with ⟨_,last⟩ | away
  · rw [last.writes,last.writes]
  · rw [DataPlan.frame _ away,DataPlan.frame _ away,addr]
    exact (v.byte p hit k small).1.symm

private theorem transfer (v : Verified x b r) (inside : Covered x b r ws) :
    Preserves x b r ps ws y ↔
      EqualReads (final (image x r).raw (exec r) (hi r) (base b r) ps)
        (final y (exec r) (hi r) (base b r) ps) ws := by
  constructor
  · exact fun old w hit => (v.replay inside ps w hit).symm.trans (old w hit)
  · exact fun old w hit => (v.replay inside ps w hit).trans (old w hit)

theorem Verified.fetch_iff (v : Verified x b r) (inside : Covered x b r ws) :
    Preserves x b r ps ws y ↔
      Agree (image x r).raw y (footprint (hi r) (base b r) ps ws) := by
  have span := v.span inside
  rw [transfer v inside,DiscoverFootprint.fetch_iff span
    (DiscoverFootprint.profile_fits v.profile span ps)]

theorem Verified.check_iff (v : Verified x b r) (inside : Covered x b r ws) :
    DiscoverFootprint.check (image x r).raw y (hi r) (base b r) ps ws = true ↔
      Preserves x b r ps ws y := by
  rw [v.fetch_iff inside]
  simp only [DiscoverFootprint.check,List.all_eq_true,beq_iff_eq,Agree]

/-- Minimality among lists of byte comparisons against same-length
payloads, including replacements that would fail ELF admission. -/
theorem Verified.minimal (v : Verified x b r) (inside : Covered x b r ws)
    (tests : List Nat) :
    (∀ y : Raw, y.size = (image x r).raw.size → Agree (image x r).raw y tests →
      Preserves x b r ps ws y) ↔ footprint (hi r) (base b r) ps ws ⊆ tests := by
  have span := v.span inside
  simp only [transfer v inside]
  exact DiscoverFootprint.minimal span (DiscoverFootprint.profile_fits v.profile span ps)
    (exec r) tests

theorem Verified.segments_iff (v : Verified x b r) :
    Preserves x b r ps (segments x b r) y ↔
      Agree (image x r).raw y (footprint (hi r) (base b r) ps (segments x b r)) :=
  v.fetch_iff (covered _ _ _)

/-- Replace one site's payload and compare exactly the rows belonging
to it in a checked capture. The baseline trace supplies all writes. -/
theorem Verified.capture_iff (v : Verified x b r) (active : r ∈ members x)
    {t : PhaseMachine.Trace} {rows : List PhaseCapture.Snapshot}
    (check : PhaseCapture.check x b t rows = true) :
    (∀ row ∈ rows, row.site = r →
      fetch (final y (exec r) (hi r) (base b r) t.stores) (base b r+row.va)
        row.bytes.length = some row.bytes) ↔
    Agree (image x r).raw y (footprint (hi r) (base b r) t.stores (segments x b r)) := by
  rw [← v.segments_iff]
  constructor
  · intro matchRows w member
    obtain ⟨p,hit,rfl⟩ := List.mem_map.mp member
    dsimp only
    rw [← v.sizes p hit]
    by_cases zero : p.filesz = 0
    · rw [zero]; rfl
    obtain ⟨row,seen,site,va,len,old⟩ := PhaseCapture.segment check active hit zero
    have fresh := matchRows row seen site
    rw [va,len] at fresh
    exact old.trans fresh.symm
  · intro same row seen site
    obtain ⟨_,_,p,hit,va,len⟩ := PhaseCapture.no_extra check seen
    rw [site] at hit
    have fromLoad : (⟨base b r+row.va,row.bytes.length⟩ : Window) ∈ segments x b r :=
      List.mem_map.mpr ⟨p,hit,by rw [va,← v.sizes p hit,len]⟩
    refine (same _ fromLoad).symm.trans (LiveMap.fetch_iff.mpr ⟨rfl,?_⟩)
    intro j lt
    rw [List.getElem?_eq_getElem lt,← site]
    exact (PhaseCapture.check_iff.mp check).2 row seen j lt

end AbiLean.DiscoverWindows
