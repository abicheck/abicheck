/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeOverlay

/-!
# Minimal backing evidence *after* private relocations

A file offset can have aliases on different pages. Keep an offset if
at least one queried alias still follows the file. List membership,
rather than multiplicity, is what matters for byte measurements.
-/
namespace AbiLean.LifetimeFootprint
open LifetimeVM (State Files peek page)
open LifetimeHandles (Ref)
open LifetimePatches (Untouched replay)
open LifetimeOverlay (Loaded Region later byte_iff)
open DiscoverFootprint (Inside offset Required)
open DataPlan (Patch)
open LiveSlices (Window)
open LiveConflict (Needed)

def addresses (ws : List Window) :=
  ws.flatMap fun w => (List.range w.size).map (w.start + ·)

def required (bias : Nat) (ps : List Patch) (ws : List Window) :=
  ((addresses ws).filter fun a =>
    ps.all fun p => (List.range 8).all fun j => page (p.addr+j) != page a).map
      fun a => offset (a-bias)

variable {ws : List Window} {a i bias size : Nat} {ps : List Patch}

theorem addr_iff : a ∈ addresses ws ↔ Needed ws a := by
  simp only [addresses,List.mem_flatMap,List.mem_map,List.mem_range,Needed]
  constructor
  · rintro ⟨w,h,j,lt,rfl⟩
    exact ⟨w,h,by omega,by omega⟩
  · rintro ⟨w,h,lo,hi⟩
    exact ⟨w,h,a-w.start,by omega,by omega⟩

theorem mem_iff : i ∈ required bias ps ws ↔
    ∃ a, Needed ws a ∧ Untouched a ps ∧ offset (a-bias) = i := by
  simp only [required,List.mem_map,List.mem_filter,addr_iff,List.all_eq_true,
    List.mem_range,bne_iff_ne,Untouched,and_assoc]

theorem earlier (hit : i ∈ required bias ps ws) : Required bias ps (Needed ws) i := by
  obtain ⟨a,need,h,rfl⟩ := mem_iff.mp hit
  refine ⟨a,need,?_,rfl⟩
  rintro p pick ⟨lo,hi⟩
  exact h p pick (a-p.addr) (by omega) (by rw [Nat.add_sub_cancel' lo])

def stable (t : State UInt8) (ws : List Window) (fs : Files UInt8) :=
  ∀ a, Needed ws a → peek (later t fs) a = peek t a

theorem stable_iff (reg : Region bias size) (span : Inside size bias (Needed ws))
    (s : State UInt8) (r : Ref) (ps : List Patch) (fs : Files UInt8) :
    stable (replay (Loaded s r bias size) ps) ws fs ↔
      ∀ i ∈ required bias ps ws, fs r.key i = s.files r.key i := by
  constructor
  · intro h i hi
    obtain ⟨a,need,clean,rfl⟩ := mem_iff.mp hi
    exact (byte_iff reg (span a need) s r ps fs).mp (h a need) clean
  · intro same a need
    apply (byte_iff reg (span a need) s r ps fs).mpr
    intro clean
    exact same _ (mem_iff.mpr ⟨a,need,clean,rfl⟩)

theorem minimum (reg : Region bias size) (span : Inside size bias (Needed ws))
    (s : State UInt8) (r : Ref) (ps : List Patch) (tests : List Nat) :
    (∀ fs : Files UInt8, (∀ i ∈ tests, fs r.key i = s.files r.key i) →
       stable (replay (Loaded s r bias size) ps) ws fs) ↔ required bias ps ws ⊆ tests := by
  simp only [stable_iff reg span]
  constructor
  · intro good i hit
    apply Classical.byContradiction
    intro missing
    let b := s.files r.key i
    let fs : Files UInt8 := fun k j =>
      if k = r.key ∧ j = i then (if b = 0 then 1 else 0) else s.files k j
    have eq := good fs (by
      intro j mem
      have ne : j ≠ i := fun eq => missing (eq ▸ mem)
      simp [fs,ne]) i hit
    change fs r.key i = b at eq
    simp only [fs,and_self,if_true] at eq
    split at eq <;> simp_all
  · exact fun sub _ agree i hit => agree i (sub hit)

/-- The first alias is private. The overlaid alias of the same file
byte still responds to later writes. -/
theorem neighbor :
    required 0 [⟨16,0⟩] [⟨12,1⟩] = [] ∧
    required 0 [⟨16,0⟩] [⟨12,1⟩,⟨4108,1⟩] = [12] := by decide +kernel

end AbiLean.LifetimeFootprint
