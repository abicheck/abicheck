/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimePatches
import AbiLean.DiscoverWindows

/-!
# What still depends on the backing file after relocation?

The reservation maps offset zero. One page later the overlay again
starts at offset zero. A store in either alias detaches only that
virtual page. Compare later file contents after the common stores.
-/
namespace AbiLean.LifetimeOverlay
open LifetimeVM (State Files Window peek page install)
open LifetimeHandles (Ref)
open LifetimePage (Follows)
open LifetimePatches (Untouched replay)
open DiscoverFootprint (offset)
open DataPlan (Patch)
open GnuImage (Raw)

def Loaded (s : State UInt8) (r : Ref) (bias size : Nat) :=
  install (install s r bias size 0) r (bias+4096) (size-4096) 0

def Region (bias size : Nat) := Window bias size ∧ 4096 < size

def Snapshot (s : State UInt8) (r : Ref) (raw : Raw) :=
  ∀ i b, raw[i]? = some b → s.files r.key i = b

variable {s : State UInt8} {r : Ref} {bias size a k i : Nat}
  {ps : List Patch} {raw : Raw} {exec : Bool}

theorem region {site : LiveSpace.Site} {b : OwnerPlacement.Bases}
    (placed : OwnerPlacement.Placed b) (dso : site ≠ .app) :
    Region (LiveSpace.base b site) (LiveSpace.hi site) := by
  obtain ⟨⟨⟨⟨l,_⟩,⟨q,_⟩,_⟩,⟨d,_⟩,hd,_⟩,⟨e,_⟩,he,_⟩ := placed
  cases site <;> simp [Region,Window,LiveSpace.base,LiveSpace.hi] <;> first | contradiction | (constructor <;> omega)

theorem overlay (reg : Region bias size) : Window (bias+4096) (size-4096) := by
  obtain ⟨⟨a,b,_,c⟩,d⟩ := reg
  unfold Window
  omega

theorem source (reg : Region bias size) (span : bias ≤ a ∧ a < bias+size)
    (s : State UInt8) (r : Ref) :
    Follows (Loaded s r bias size) a r.key (offset (a-bias)) := by
  by_cases front : a < bias+4096
  · have away := (LifetimePage.away (a := a) (overlay reg) (by omega)
      (install s r bias size 0) r 0).1
    refine ⟨_,away.trans (LifetimePage.installed reg.1 span s r 0).1,rfl,rfl,?_⟩
    have h := LifetimePage.bounds a
    have w := (LifetimePage.window reg.1 a).mpr span
    simp only [offset]
    split <;> omega
  · have inSecond : bias+4096 ≤ a ∧ a < bias+4096+(size-4096) := by omega
    refine ⟨_,(LifetimePage.installed (overlay reg) inSecond
      (install s r bias size 0) r 0).1,rfl,rfl,?_⟩
    have h := LifetimePage.bounds a
    have w := (LifetimePage.window (overlay reg) a).mpr inSecond
    simp only [offset]
    split <;> omega

theorem same (reg : Region bias size) (span : bias ≤ a ∧ a < bias+size)
    (fit : DiscoverOverlay.Profile raw exec size) (src : Snapshot s r raw) (ps : List Patch) :
    peek (replay (Loaded s r bias size) ps) a =
      DiscoverFootprint.final raw exec size bias ps a := by
  have init := source reg span s r
  obtain ⟨_,hit,_⟩ := source reg span s r
  apply LifetimePatches.byte hit
  rw [LifetimePage.follows init,DiscoverFootprint.at_offset span]
  have avail := (fit.span bias a).mpr span
  rw [DiscoverFootprint.at_offset span] at avail
  obtain ⟨b,eq⟩ := Option.ne_none_iff_exists'.mp avail
  rw [eq]
  exact congrArg some (src _ _ eq)

theorem one_source {s : State UInt8} {a k i q j : Nat} (x : Follows s a k i)
    (y : Follows s a q j) : k = q ∧ i = j := by
  obtain ⟨p,hp,_,rfl,rfl⟩ := x
  obtain ⟨t,ht,_,rfl,rfl⟩ := y
  cases Option.some.inj (hp.symm.trans ht)
  exact ⟨rfl,rfl⟩

theorem remains (reg : Region bias size) (span : bias ≤ a ∧ a < bias+size) :
    Follows (replay (Loaded s r bias size) ps) a k i ↔
      (k = r.key ∧ i = offset (a-bias)) ∧ Untouched a ps := by
  rw [LifetimePatches.clean_iff]
  have src := source reg span s r
  exact and_congr_left' ⟨fun hit => one_source hit src,by rintro ⟨rfl,rfl⟩; exact src⟩

def later (s : State UInt8) (fs : Files UInt8) := {s with files := fs}

private theorem replace (s : State UInt8) (fs : Files UInt8) (a : Nat) :
    peek (later s fs) a = peek s a ↔ ∀ k i, Follows s a k i → fs k i = s.files k i := by
  cases h : s.pages (page a) with
  | none => simp [later,peek,h,Follows]
  | some p => cases t : p.copy <;> simp [later,peek,h,Follows,LifetimeVM.Page.byte,t]

/-- Exact even after several compensating file changes. The maps,
private memory and the lengths of the underlying files are fixed. -/
theorem byte_iff (reg : Region bias size) (span : bias ≤ a ∧ a < bias+size)
    (s : State UInt8) (r : Ref) (ps : List Patch) (fs : Files UInt8) :
    let t := replay (Loaded s r bias size) ps
    peek (later t fs) a = peek t a ↔
      (Untouched a ps → fs r.key (offset (a-bias)) = s.files r.key (offset (a-bias))) := by
  dsimp only
  rw [replace,LifetimePatches.same_files]
  simp only [remains reg span]
  constructor
  · exact fun all clean => all _ _ ⟨⟨rfl,rfl⟩,clean⟩
  · rintro keep _ _ ⟨⟨rfl,rfl⟩,clean⟩
    exact keep clean

end AbiLean.LifetimeOverlay
