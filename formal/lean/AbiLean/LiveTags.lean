/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LiveMap
import AbiLean.LiveSlices

/-!
# Recovering the dynamic tags from relocated memory

Program headers are fixed at mapping time. We use them to find the
entire PT_DYNAMIC segment. Both words of every row, including DT_NULL
and padding, are fetched again before following any table address.
-/
namespace AbiLean.LiveTags
open GnuImage (Image Raw Segment Tag headers select decode rows tagAt)
open LiveMap (fetch Maps)
open LiveSlices (Window Read Agree Available)
open DataMemory (Memory)

def segment (i : Image) := (select (headers i.raw) 2).head?

def includeSegment (s : Option Segment) (ws : List Window) : List Window :=
  match s with
  | none => ws
  | some d => ⟨d.va,d.filesz⟩ :: ws

def windows (i : Image) := includeSegment (segment i)

private theorem include_mem {d : Segment} {s : Option Segment} (h : s = some d)
    (ws : List Window) : Window.mk d.va d.filesz ∈ includeSegment s ws := by
  rw [h]
  exact List.mem_cons_self _ _

def get (m : Memory) (bias : Nat) : Read := fun p n => fetch m (bias+p) n

def entry (get : Read) (d : Segment) (index : Nat) : Option Tag := do
  let p := d.va + index*16
  let key ← get p 8
  let arg ← get (p+8) 8
  return (DsoLoad.littleEndian key,DsoLoad.littleEndian arg)

def refresh (i : Image) (get : Read) : Option Image := do
  let d ← segment i
  let raw ← (List.range (d.filesz / 16)).mapM (entry get d)
  let tags ← decode raw
  return {i with tags}

/-- The selected RW segment contains all the dynamic rows. -/
def Embedded (i : Image) :=
  DataImage.Ordered i ∧ ∃ rw d, segment i = some d ∧ rw ∈ i.loads ∧
    GnuImage.Load i.raw rw 6 ∧ GnuImage.Embedded rw d ∧
    GnuImage.TagSpec (rows i.raw d) i.tags

def Same (m m' : Memory) (bias : Nat) (ws : List Window) :=
  ∀ w ∈ ws, ∀ j < w.size, m' (bias+w.start+j) = m (bias+w.start+j)

variable {raw : Raw} {i : Image} {c : Bool} {bias : Nat} {m m' : Memory}
  {d : Segment} {ws : List Window}

theorem ordinary (ok : GnuImage.Profile raw c i) : Embedded i := by
  refine ⟨DataImage.ordinary ok,?_⟩
  obtain ⟨_,_,rw,d,_,dyn,layout,r,loads,_,tags⟩ := ok
  obtain ⟨_,_,load,_,_,_,_,_,_,_,embed,_⟩ := layout
  exact ⟨rw,d,by simp [segment,r,dyn],by simp [loads],r.symm ▸ load,embed,by rw [r]; exact tags⟩

theorem leaf (ok : PageImage.Profile raw i) : Embedded i := by
  refine ⟨ok.ordered,?_⟩
  obtain ⟨_,_,rw,d,_,dyn,layout,r,loads,_,tags⟩ := ok
  obtain ⟨_,_,load,_,_,_,_,_,_,_,_,_,_,embed,_⟩ := layout
  exact ⟨rw,d,by simp [segment,r,dyn],by simp [loads],r.symm ▸ load,embed,by rw [r]; exact tags⟩

private theorem traverse {α β : Type} (f : α → Option β) (g : α → β) (xs : List α)
    (h : ∀ a ∈ xs, f a = some (g a)) : xs.mapM f = some (xs.map g) := by
  induction xs with
  | nil => rfl
  | cons a l ih =>
    rw [List.mapM_cons,h a (by simp),ih (fun x hx => h x (List.mem_cons_of_mem _ hx))]
    rfl

private theorem finish {read : Read} (seg : segment i = some d)
    (tags : GnuImage.TagSpec (rows i.raw d) i.tags)
    (word : ∀ k, k+8 ≤ d.filesz →
      read (d.va+k) 8 = some (GnuImage.slice i.raw (d.offset+k) 8)) :
    refresh i read = some i := by
  have each (n : Nat) (hn : n ∈ List.range (d.filesz / 16)) :
      entry read d n = some (tagAt i.raw d n) := by
    have := List.mem_range.mp hn
    simp only [entry,tagAt,word (n*16) (by omega),Nat.add_assoc d.va,
      word (n*16+8) (by omega),Nat.add_assoc d.offset,bind,Option.some_bind]
    <;> rfl
  have hit := traverse (entry read d) (tagAt i.raw d) (List.range (d.filesz/16)) each
  have decodeOK := (GnuImage.tags_iff _ _).mpr tags
  unfold rows at decodeOK
  simp only [refresh,seg,bind,Option.some_bind,hit,decodeOK]
  <;> rfl

private theorem wordAt {rw : Segment} (ordered : DataImage.Ordered i)
    (mem : rw ∈ i.loads) (bound : rw.offset + rw.filesz ≤ i.raw.size)
    (embed : GnuImage.Embedded rw d) (k : Nat) (fit : k+8 ≤ d.filesz) :
    GnuImage.read i (d.va+k) 8 = some (GnuImage.slice i.raw (d.offset+k) 8) := by
  obtain ⟨start,stop,va,_⟩ := embed
  have hit : GnuImage.Covers i.raw rw (d.va+k) 8 :=
    ⟨by omega,by omega,by omega,bound⟩
  apply Option.map_eq_some.mpr
  refine ⟨rw,ordered.locates mem hit,?_⟩
  exact congrArg (fun x => GnuImage.slice i.raw x 8)
    (show GnuImage.offsetOf rw (d.va+k) = d.offset+k by unfold GnuImage.offsetOf; omega)

private theorem preserve {p n : Nat} {bs : DsoLoad.Bytes}
    (mapped : Maps m i bias) (hit : GnuImage.read i p n = some bs)
    (eq : ∀ j < n, m' (bias+p+j) = m (bias+p+j)) :
    get m' bias p n = some bs := mapped.preserve hit eq

theorem restored (ok : Embedded i) (mapped : Maps m i bias)
    (same : Same m m' bias (windows i ws)) :
    refresh i (get m' bias) = some i := by
  obtain ⟨ordered,rw,d,seg,mem,load,embed,tags⟩ := ok
  refine finish seg tags ?_
  intro k fit
  obtain ⟨_,_,_,_,_,_,bound⟩ := load
  refine preserve mapped (wordAt ordered mem bound embed k fit) ?_
  intro j hj
  have member := include_mem seg ws
  have lt : k+j < d.filesz := Nat.lt_of_lt_of_le (Nat.add_lt_add_left hj k) fit
  rw [← Nat.add_assoc bias d.va k, Nat.add_assoc (bias + d.va) k j]
  exact same _ member (k+j) lt

theorem tables (i : Image) (mapped : Maps m i bias) (avail : Available i ws)
    (same : Same m m' bias (windows i ws)) : Agree i (get m' bias) ws := by
  intro w hw
  obtain ⟨bs,read⟩ := avail w hw
  rw [read]
  apply mapped.preserve read
  apply same w
  unfold windows includeSegment
  split <;> simp [hw]

end AbiLean.LiveTags
