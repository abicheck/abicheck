/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataFiles
import AbiLean.DataPlacement

/-!
# Byte relocation and the two observed returns

The addresses in the relocation list come from the caller and exported
symbols. The statements concern execution of this plan. Whether a candidate
passes version admission and symbol resolution is a separate link check.
-/
namespace AbiLean.DataExecution
open DataFiles (Host Base Data Primary Supplied)
open DataPlacement (Bases Valid Placed initial patches)
open DataMemory (Memory load)
open DataPlan (Patch applyAll)
open GnuImage (read)
open RelayFiles (File)
open DsoCall (Words)

def layout (u : Base) (d : Data) : DataPlacement.Layout :=
  ⟨u.frame.left.got,u.frame.right.got,u.a.request.got,d.slot.value,d.info.addend,
    u.symA.value,u.symB.value⟩

def memory (u : Base) (d : Data) (b : Bases) (ps : List Patch) : Memory :=
  applyAll (initial u.app u.left u.right d.img b) ps

def words (u : Base) (d : Data) (b : Bases) (ps : List Patch) : Words :=
  fun addr => load (memory u d b ps) addr 8

def values (u : Base) (d : Data) (b : Bases) (ps : List Patch) : Words :=
  fun addr => load (memory u d b ps) addr 4

def body (u : Base) (d : Data) (b : Bases) (ps : List Patch) : RelayCPU.Body :=
  DataCPU.body u.left u.right b.left b.right (words u d b ps) (values u d b ps)

variable {h : Host} {u : Base} {d : Data} {f : File} {b : Bases} {ps : List Patch} {x y : Nat}

private theorem instructions (primary : Primary h u) :
    DataCPU.Left u.left u.symA.value u.symA.size u.a.request.got ∧
    DataCPU.Right u.right u.symB.value u.symB.size := by
  obtain ⟨_,_,_,_,_,_,_,_,_,fixed⟩ := primary
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,a,c⟩ := fixed
  exact ⟨a,c⟩

theorem valid (primary : Primary h u) (supplied : Supplied u f d) : Valid (layout u d) := by
  obtain ⟨⟨sizeA,endA,_⟩,⟨sizeB,endB,_⟩⟩ := instructions primary
  obtain ⟨_,_,⟨_,caller⟩,_,reader,_⟩ := primary
  obtain ⟨⟨_,_,_,_,_,_,a,a',aa⟩,⟨_,_,_,_,_,_,c,c',ca⟩,_,_,_,_,_,_,ne,_⟩ := caller
  obtain ⟨g,g',ga,_⟩ := reader.got_bounds
  obtain ⟨_,provider,symbols,_⟩ := supplied
  have mem : d.slot ∈ d.info.lib.symbols := by simp [symbols]
  obtain ⟨_,s,s',sa,_,v,v',va,_,apart⟩ := provider.bounds mem
  exact ⟨a,a',aa,c,c',ca,ne,g,g',ga,s,s',sa,v,v',va,apart,
    show u.symA.value < 4096 by omega,show u.symB.value < 4096 by omega⟩

/-- Permuting the four independent relocations leaves every byte fixed. -/
theorem reordered (primary : Primary h u) (supplied : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b)) :
    memory u d b ps = memory u d b (patches (layout u d) b) :=
  (DataPlan.reorder _ (DataPlacement.separated placed (valid primary supplied)) perm.symm).symm

/-- Every file-backed read inside any of the three instruction pages
sees the same bytes in relocated memory. This also covers the caller's
record and the signed RIP-relative operand of the first function. -/
theorem code_bytes (primary : Primary h u) (supplied : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b)) {pc n : Nat} {bs : DsoLoad.Bytes} :
    (0x400000 ≤ pc → pc+n ≤ 0x401000 → read u.app pc n = some bs →
      DataMemory.Contains (memory u d b ps) pc bs) ∧
    (pc+n ≤ 4096 → read u.left pc n = some bs →
      DataMemory.Contains (memory u d b ps) (b.left+pc) bs) ∧
    (pc+n ≤ 4096 → read u.right pc n = some bs →
      DataMemory.Contains (memory u d b ps) (b.right+pc) bs) := by
  have subset : ∀ q ∈ ps, q ∈ patches (layout u d) b := fun _ h => perm.mem_iff.mp h
  have frame := fun a => DataPlacement.code_frame (p := a) placed (valid primary supplied) subset
  obtain ⟨app,_,_,left,_,_,right,_⟩ := primary
  constructor
  · intro lo hi hit k lt
    obtain ⟨len,bytes,_⟩ := (DataImage.ordinary app).bytes hit
    rw [memory,frame (pc+k) _ (Or.inl (by omega)),DataPlacement.initial_app (by omega) (by omega)]
    exact bytes k lt
  constructor
  · intro hi hit k lt
    obtain ⟨len,bytes,_⟩ := (DataImage.ordinary left).bytes hit
    rw [memory,frame (b.left+pc+k) _ (Or.inr (Or.inl (by omega))),Nat.add_assoc,
      DataPlacement.initial_left placed (by omega)]
    exact bytes k lt
  · intro hi hit k lt
    obtain ⟨len,bytes,_⟩ := (DataImage.ordinary right).bytes hit
    rw [memory,frame (b.right+pc+k) _ (Or.inr (Or.inr (by omega))),Nat.add_assoc,
      DataPlacement.initial_right placed (by omega)]
    exact bytes k lt

theorem execute (primary : Primary h u) (supplied : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b))
    (first : ElfCall.word (read d.img) d.info.addend = some x)
    (second : ElfCall.word (read u.app) (u.frame.ptr+4) = some y) :
    DataCPU.Execution u.app u.frame (body u d b ps) (words u d b ps) x y := by
  have caller := primary.2.2.1.2
  have ptr : 0x400000 ≤ u.frame.ptr ∧ u.frame.ptr+8 ≤ 0x401000 := by
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,lo,hi,_⟩ := caller
    exact ⟨lo,hi⟩
  have xo := (supplied.1.ordered.word first).1
  have ya := ((DataImage.ordinary primary.1).word second).1
  obtain ⟨a,c,g,p,xv,yv⟩ := DataPlacement.reads (left := u.left) (right := u.right)
    placed (valid primary supplied) perm xo ya ptr
  obtain ⟨left,right⟩ := instructions primary
  exact DataCPU.execute (words := words u d b ps) (data := values u d b ps)
    caller left right placed.1 a c g p xv yv

theorem observation_iff (primary : Primary h u) (supplied : Supplied u f d) (placed : Placed b)
    (perm : ps.Perm (patches (layout u d) b))
    (first : ElfCall.word (read d.img) d.info.addend = some x)
    (second : ElfCall.word (read u.app) (u.frame.ptr+4) = some y)
    {v w status : Nat} :
    DataCPU.Observation u.app (words u d b ps) (body u d b ps) v w status ↔
      v = x ∧ w = y ∧ status = NeededMachine.result x y % 256 :=
  (execute primary supplied placed perm first second).observation_iff

end AbiLean.DataExecution
