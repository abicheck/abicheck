/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedPage
import AbiLean.LifetimeWindows
import AbiLean.TimedLoop

/-!
# One mutable DSO in the relocation address space

Cache setup uses the sealed baseline. Before each subsequent decode,
including the last one, a finite list of byte writes may reach the
selected ordinary backing object. The other images keep the normal
placed memory. The projection changes no descriptor or placement.
-/
namespace AbiLean.TimedMemory
open TimedPage (Event patches run before files)
open LifetimeVM (peek)
open LifetimeWindows (seed mapped)
open LiveSpace (Site base hi lo)
open PhaseData (Inputs image members initial body)
open PhaseFrame (Safe updates)
open DataPlan (Patch applyAll)
open OwnerPlacement (Bases)
open DataMemory (Memory)
open DiscoverWindows (Verified)
open DiscoverFootprint (offset)
open LiveSlices (Window)

structure Edit where
  off : Nat
  byte : UInt8
  deriving Repr, DecidableEq

abbrev Edits := Nat → List Edit

structure Target where
  site : Site
  key : Nat

def gap (key : Nat) (edits : Edits) (i : Nat) :=
  (edits i).map fun e => Event.file key e.off e.byte

def timeline (key : Nat) (edits : Edits) (n : Nat) : List Patch → List Event
  | [] => gap key edits n
  | p :: ps => gap key edits n ++ Event.patch p :: timeline key edits (n+1) ps

def events (dst : Target) (prep : List Patch) (edits : Edits) (front : List Patch) :=
  prep.map Event.patch ++ timeline dst.key edits 0 front

def Fits (x : Inputs) (dst : Target) (edits : Edits) :=
  ∀ i, ∀ e ∈ edits i, e.off < (image x dst.site).raw.size

def span (b : Bases) (dst : Target) (a : Nat) :=
  base b dst.site ≤ a ∧ a < base b dst.site + hi dst.site

instance (b : Bases) (dst : Target) (a : Nat) : Decidable (span b dst a) := by
  unfold span
  infer_instance

def view (x : Inputs) (b : Bases) (dst : Target) (prep : List Patch) (edits : Edits)
    (front : List Patch) : Memory :=
  let s := mapped dst.key (image x dst.site).raw (base b dst.site) (hi dst.site)
  let state := run s (events dst prep edits front)
  fun a => if span b dst a then peek state a else applyAll (initial x b) (prep ++ front) a

/-- Independently compute the file value as of page detachment or
the current read, whichever came first. No simulated page copies. -/
def backing (x : Inputs) (b : Bases) (dst : Target) (prep : List Patch) (edits : Edits)
    (front : List Patch) (a : Nat) :=
  let fs := (seed dst.key (image x dst.site).raw).files
  files fs (before a (events dst prep edits front)) dst.key (offset (a-base b dst.site))

variable {x : Inputs} {b : Bases} {z : Nat} {s : Site} {w : Window} {j a : Nat}
  {dst : Target} {front : List Patch}

theorem projection (d : Target) (prep : List Patch) (edits : Edits) (ps : List Patch) :
    patches (events d prep edits ps) = prep ++ ps := by
  have vanish (i : Nat) : patches (gap d.key edits i) = [] := by
    unfold gap
    induction edits i with
    | nil => rfl
    | cons _ _ ih => exact ih
  have line (i : Nat) : patches (timeline d.key edits i ps) = ps := by
    induction ps generalizing i with
    | nil => exact vanish i
    | cons p ps ih => rw [timeline,TimedPage.patches_append,vanish,List.nil_append,patches,ih]
  rw [events,TimedPage.patches_append,line]
  congr 1
  induction prep with
  | nil => rfl
  | cons p prep ih => exact congrArg (List.cons p) ih

theorem untouched (safe : Safe x b z) (active : s ∈ members x)
    (fits : LiveLayout.Fits x.u b front) (hit : w ∈ body x s) (lt : j < w.size)
    (m : Memory) :
    applyAll m (updates x b z ++ front) (base b s+w.start+j) = m (base b s+w.start+j) := by
  obtain ⟨⟨_,main⟩,⟨_,file⟩,_⟩ := safe.valid
  rw [PhaseSchedule.append]
  exact (LiveLayout.same safe.placed (AliasPlacement.valid main file)
    (safe.body_guard active) fits w hit j lt).trans (safe.unaffected active m w hit j lt)

theorem at_site (safe : Safe x b z) (dso : dst.site ≠ .app)
    (active : dst.site ∈ members x) (fits : LiveLayout.Fits x.u b front)
    (hit : w ∈ body x dst.site) (lt : j < w.size) (edits : Edits) :
    let a := base b dst.site + w.start + j
    view x b dst (updates x b z) edits front a =
      some (backing x b dst (updates x b z) edits front a) := by
  have limits := LiveLayout.guard_iff.mp (safe.body_guard active) _ hit
  have inside : span b dst (base b dst.site + w.start + j) := by
    unfold span; omega
  let s := seed dst.key (image x dst.site).raw
  have follows := LifetimeOverlay.source (LifetimeOverlay.region safe.placed dso) inside s ⟨0,dst.key⟩
  dsimp only [view,mapped]
  rw [if_pos inside,TimedPage.byte follows,projection]
  exact untouched safe active fits hit lt _

theorem other (safe : Safe x b z) (dso : dst.site ≠ .app) (diff : s ≠ dst.site)
    (active : s ∈ members x) (fits : LiveLayout.Fits x.u b front)
    (hit : w ∈ body x s) (lt : j < w.size) (edits : Edits) :
    let a := base b s + w.start + j
    view x b dst (updates x b z) edits front a = initial x b a := by
  have limits := LiveLayout.guard_iff.mp (safe.body_guard active) _ hit
  have sep := LiveSpace.disjoint safe.placed diff
  have zero : lo dst.site = 0 := by cases h : dst.site <;> first | rfl | exact (dso h).elim
  have out : ¬ span b dst (base b s + w.start + j) := by unfold span; omega
  dsimp only [view]
  rw [if_neg out]
  exact untouched safe active fits hit lt _

theorem original (safe : Safe x b z) (verified : Verified x b s) (active : s ∈ members x)
    (hit : w ∈ body x s) (lt : j < w.size) (key : Nat) :
    let a := base b s + w.start + j
    initial x b a = some ((seed key (image x s).raw).files key (offset (a-base b s))) := by
  obtain ⟨_,read⟩ := (safe.valid.tables active).2 w hit
  obtain ⟨p,found,_⟩ := Option.map_eq_some.mp read
  have mem := List.mem_of_find?_eq_some found
  have bounds : GnuImage.Covers (image x s).raw p w.start w.size :=
    of_decide_eq_true (List.find?_some (p := fun p => decide (GnuImage.Covers (image x s).raw p w.start w.size)) found)
  have size := verified.sizes p mem
  unfold GnuImage.Covers at bounds
  have inSeg : w.start+j-p.va < p.memsz := by omega
  obtain ⟨eq,total⟩ := verified.byte p mem _ inSeg
  rw [show base b s+p.va+(w.start+j-p.va) = base b s+w.start+j by omega] at eq total
  have limits := LiveLayout.guard_iff.mp (safe.body_guard active) _ hit
  rw [DiscoverFootprint.at_offset (by omega)] at eq
  dsimp only
  rw [← eq] at total ⊢
  obtain ⟨bb,h⟩ := Option.ne_none_iff_exists'.mp total
  rw [h]
  exact congrArg some (LifetimeWindows.snapshot key _ _ _ h).symm

end AbiLean.TimedMemory
