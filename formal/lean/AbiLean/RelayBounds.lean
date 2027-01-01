/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayImages
import AbiLean.RelayAddress

/-!
# Memory extents of the loaded objects

The executable and each reachable DSO occupy separate two-page windows.
Bounds use p_memsz, including any zero-filled suffix. Rounding out to
the enclosing 4 KiB pages preserves separation between different owners.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw Segment)
open NeededBinding (Biases)
open RelayPatch (Owner)
open RelayAddress (base)

def LoadedSegment (i : Input) : Owner → Segment → Prop
  | none, seg => seg ∈ i.app.loads
  | some x, seg => x ∈ i.world.names ∧ ∃ d, i.find x = some d ∧ seg ∈ d.img.loads

def loadStart (bias : Biases) (owner : Owner) (seg : Segment) : Nat :=
  base bias owner + seg.va

def loadEnd (bias : Biases) (owner : Owner) (seg : Segment) : Nat :=
  loadStart bias owner seg + seg.memsz

def pageStart (a : Nat) := a / 4096 * 4096
def pageEnd (a : Nat) := (a + 4095) / 4096 * 4096

private def origin (bias : Biases) : Owner → Nat
  | none => 0x400000
  | some x => bias x

variable {raw : Raw} {fs : List File} {i : Input} {bias : Biases}
  {a b : Owner} {p q : Segment}

theorem LoadedSegment.header (input : Inputs raw fs i) (hit : LoadedSegment i a p) :
    ∃ file, (match a with
      | none => file = raw
      | some x => (x,file) ∈ fs) ∧ p ∈ GnuImage.headers file ∧ p.kind = 1 := by
  have ph {file client img} (layout : GnuImage.Profile file client img) (mem : p ∈ img.loads) :
      p ∈ GnuImage.headers file ∧ p.kind = 1 := by
    obtain ⟨_,_,_,_,rows,_,_,_,loads,_⟩ := layout
    rw [loads,← rows] at mem
    simpa [GnuImage.select] using mem
  cases a with
  | none => exact ⟨raw,rfl,ph input.1 hit⟩
  | some x =>
    obtain ⟨_,d,find,mem⟩ := hit
    have member := DsoScope.First.member _ ((DsoScope.pick_some _ _ _).mp find)
    obtain ⟨f,hf,valid⟩ := input.2.2.1.member member
    have name : d.lib.name = x := by
      obtain ⟨_,_,_,_,eq⟩ := (DsoScope.pick_some _ _ _).mp find
      exact eq
    refine ⟨f.2,?_,ph valid.1 mem⟩
    change (x,f.2) ∈ fs
    rw [← name,← valid.2.2.1]
    exact hf

private theorem enclosed (small : SmallLoads i)
    (placed : RelayAddress.Admissible i.world.names bias) (hit : LoadedSegment i a p) :
    origin bias a ≤ loadStart bias a p ∧ loadEnd bias a p ≤ origin bias a + 8192 ∧
    origin bias a % 4096 = 0 ∧ origin bias a + 8192 ≤ 2^47 := by
  cases a with
  | none =>
    obtain ⟨lo,hi⟩ := small.1 _ hit
    simp only [origin,loadEnd,loadStart,base,Nat.zero_add]
    exact ⟨lo,hi,trivial,by decide⟩
  | some x =>
    obtain ⟨active,d,found,mem⟩ := hit
    have member := DsoScope.First.member _ ((DsoScope.pick_some _ _ _).mp found)
    have bound := (small.2 d member p mem).2
    obtain ⟨_,aligned,hi⟩ := placed.1 x active
    simp only [origin,loadEnd,loadStart,base]
    omega

private theorem separate (placed : RelayAddress.Admissible i.world.names bias)
    (left : LoadedSegment i a p) (right : LoadedSegment i b q) (diff : a ≠ b) :
    origin bias a + 8192 ≤ origin bias b ∨ origin bias b + 8192 ≤ origin bias a := by
  cases a with
  | none =>
    cases b with
    | none => contradiction
    | some y => exact Or.inl (placed.1 y right.1).1
  | some x =>
    cases b with
    | none => exact Or.inr (placed.1 x left.1).1
    | some y => exact placed.2 x left.1 y right.1 (fun h => diff (congrArg some h))

theorem loads_canonical (small : SmallLoads i)
    (placed : RelayAddress.Admissible i.world.names bias) (hit : LoadedSegment i a p) :
    loadEnd bias a p ≤ 2^47 ∧ pageEnd (loadEnd bias a p) ≤ 2^47 := by
  obtain ⟨_,endBound,_,hi⟩ := enclosed small placed hit
  unfold pageEnd
  omega

theorem loads_disjoint (small : SmallLoads i)
    (placed : RelayAddress.Admissible i.world.names bias)
    (left : LoadedSegment i a p) (right : LoadedSegment i b q) (diff : a ≠ b) :
    loadEnd bias a p ≤ loadStart bias b q ∨ loadEnd bias b q ≤ loadStart bias a p := by
  obtain ⟨la,ha,_⟩ := enclosed small placed left
  obtain ⟨lb,hb,_⟩ := enclosed small placed right
  have order := separate placed left right diff
  omega

theorem load_pages_disjoint (small : SmallLoads i)
    (placed : RelayAddress.Admissible i.world.names bias)
    (left : LoadedSegment i a p) (right : LoadedSegment i b q) (diff : a ≠ b) :
    pageEnd (loadEnd bias a p) ≤ pageStart (loadStart bias b q) ∨
    pageEnd (loadEnd bias b q) ≤ pageStart (loadStart bias a p) := by
  obtain ⟨la,ha,aa,_⟩ := enclosed small placed left
  obtain ⟨lb,hb,ab,_⟩ := enclosed small placed right
  have order := separate placed left right diff
  unfold pageStart pageEnd
  omega

end AbiLean.RelayFiles
