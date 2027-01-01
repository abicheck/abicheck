/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.GnuImage
import AbiLean.NeededMachine

/-!
# Direct reader of a GOT-bound data object

A fixed-address GNU ld executable starts with a near call. Its local
reader loads an object address from a RIP-relative slot, reads one
32-bit field, and returns. The low byte becomes the Linux exit status.

Code is immutable. The operand maps supply relocated 64-bit words and
32-bit object contents at absolute addresses. Representation, object
bounds and the binding of the slot are external to the instruction
model. A single non-aliasing saved continuation models the stack.
-/
namespace AbiLean.ExportCPU
open GnuImage (Image read executable uint)
open DsoCall (Words)
open NeededMachine (Regs Cpu relative)

/-- Entry, continuation and pointer load. The gaps between the two
executed ranges may contain any padding. -/
abbrev Head (img : Image) (got pc : Nat) : Prop :=
  0x401000 ≤ got ∧ got + 8 ≤ 0x402000 ∧ got % 8 = 0 ∧
  0x400000 ≤ img.entry ∧ img.entry + 14 ≤ 0x401000 ∧
  executable img img.entry 14 = true ∧
  read img img.entry 1 = some [0xe8] ∧ relative (read img) (img.entry+1) = some pc ∧
  read img (img.entry+5) 1 = some [0x89] ∧ read img (img.entry+6) 1 = some [0xc7] ∧
  read img (img.entry+7) 1 = some [0xb8] ∧ uint img (img.entry+8) 4 = some 60 ∧
  read img (img.entry+12) 1 = some [0x0f] ∧ read img (img.entry+13) 1 = some [0x05] ∧
  0x400000 ≤ pc ∧ read img pc 1 = some [0x48] ∧
  read img (pc+1) 2 = some [0x8b,0x05] ∧ relative (read img) (pc+3) = some got ∧
  read img (pc+7) 1 = some [0x8b]

/-- The ModR/M byte selects [RAX], [RAX+disp8] or [RAX+disp32].
Negative displacements are outside the object-relative fragment.
There is no word-alignment restriction on the field offset. -/
abbrev Tail (img : Image) (pc off : Nat) : Prop :=
  (read img (pc+8) 1 = some [0] ∧ off = 0 ∧ read img (pc+9) 1 = some [0xc3] ∧
    pc+10 ≤ 0x401000 ∧ executable img pc 10 = true) ∨
  (read img (pc+8) 1 = some [0x40] ∧ uint img (pc+9) 1 = some off ∧ off < 128 ∧
    read img (pc+10) 1 = some [0xc3] ∧ pc+11 ≤ 0x401000 ∧ executable img pc 11 = true) ∨
  (read img (pc+8) 1 = some [0x80] ∧ uint img (pc+9) 4 = some off ∧ off < 2^31 ∧
    read img (pc+13) 1 = some [0xc3] ∧ pc+14 ≤ 0x401000 ∧ executable img pc 14 = true)

def Code (img : Image) (got off : Nat) : Prop := ∃ pc, Head img got pc ∧ Tail img pc off

private def displacement (img : Image) (pc : Nat) : Option Nat :=
  if read img (pc+8) 1 = some [0] then some 0
  else if read img (pc+8) 1 = some [0x40] then uint img (pc+9) 1
  else uint img (pc+9) 4

def decode (img : Image) (got : Nat) : Option Nat := do
  let pc ← relative (read img) (img.entry+1)
  let off ← displacement img pc
  if Head img got pc ∧ Tail img pc off then some off else none

theorem Code.got {img : Image} {got off : Nat} (code : Code img got off) : 0x401000 ≤ got ∧ got + 8 ≤ 0x402000 := by
  obtain ⟨_,⟨lo,hi,_⟩,_⟩ := code
  exact ⟨lo,hi⟩

variable {img : Image} {got pc off ptr n : Nat} {table data : Words}

theorem Code.aligned (code : Code img got off) : got % 8 = 0 := by
  obtain ⟨_,⟨_,_,align,_⟩,_⟩ := code
  exact align

theorem Code.bound (code : Code img got off) : off < 2^31 := by
  obtain ⟨_,_,tail⟩ := code
  rcases tail with ⟨_,rfl,_⟩ | ⟨_,_,small,_⟩ | ⟨_,_,large,_⟩ <;> omega

private theorem displacement_of_tail (tail : Tail img pc off) :
    displacement img pc = some off := by
  rcases tail with ⟨mode,rfl,_⟩ | ⟨mode,eq,_⟩ | ⟨mode,eq,_⟩
  · simp [displacement,mode]
  · simp [displacement,mode,eq]
  · simp [displacement,mode,eq]

theorem decode_iff : decode img got = some off ↔ Code img got off := by
  constructor
  · intro ok
    obtain ⟨pc,_,next⟩ := Option.bind_eq_some.mp ok
    obtain ⟨d,_,checked⟩ := Option.bind_eq_some.mp next
    split at checked
    · cases checked
      exact ⟨pc,by assumption⟩
    · contradiction
  · rintro ⟨pc,head,tail⟩
    have accepted := And.intro head tail
    obtain ⟨_,_,_,_,_,_,_,call,_⟩ := head
    simp only [decode,bind,Option.bind,call,displacement_of_tail tail,if_pos accepted]

/-- Instruction decoding in this transition depends only on the PC
and immutable instruction bytes. It receives no target or field offset. -/
def step (img : Image) (table data : Words) : Cpu → Option Cpu
  | .exited _ => none
  | .live r => do
    match ← read img r.pc 1 with
    | [0xe8] =>
      guard (r.saved = none)
      let dst ← relative (read img) (r.pc+1)
      return .live {r with pc := dst, saved := some (r.pc+5)}
    | [0x48] =>
      guard (read img (r.pc+1) 2 = some [0x8b,0x05])
      let slot ← relative (read img) (r.pc+3)
      let address ← table slot
      return .live {r with pc := r.pc+7, ax := address}
    | [0x8b] =>
      let (disp,size) ← (do
        match ← read img (r.pc+1) 1 with
        | [0] => return (0,2)
        | [0x40] =>
          let d ← uint img (r.pc+2) 1
          guard (d < 128)
          return (d,3)
        | [0x80] =>
          let d ← uint img (r.pc+2) 4
          guard (d < 2^31)
          return (d,6)
        | _ => none)
      let value ← data (r.ax+disp)
      return .live {r with pc := r.pc+size, ax := value}
    | [0xc3] =>
      let ret ← r.saved
      return .live {r with pc := ret, saved := none}
    | [0x89] =>
      guard (read img (r.pc+1) 1 = some [0xc7])
      return .live {r with pc := r.pc+2, di := r.ax}
    | [0xb8] =>
      let imm ← uint img (r.pc+1) 4
      return .live {r with pc := r.pc+5, ax := imm}
    | [0x0f] =>
      guard (read img (r.pc+1) 1 = some [0x05] ∧ r.ax = 60)
      return .exited (r.di % 256)
    | _ => none

def run (img : Image) (table data : Words) : Nat → Cpu → Option Cpu
  | 0, s => some s
  | n+1, s => (run img table data n s).bind (step img table data)

def Execution (img : Image) (table data : Words) (n : Nat) : Prop :=
  ∀ di ax r12,
    let start := Cpu.live ⟨img.entry,di,ax,r12,none⟩
    run img table data 4 start = some (.live ⟨img.entry+5,di,n,r12,none⟩) ∧
    run img table data 7 start = some (.exited (n%256))

def Observation (img : Image) (table data : Words) (value status : Nat) : Prop :=
  ∃ di ax r12 r,
    let start := Cpu.live ⟨img.entry,di,ax,r12,none⟩
    run img table data 4 start = some (.live r) ∧ r.ax = value ∧
    run img table data 7 start = some (.exited status)

theorem run_add {k : Nat} {s v : Cpu} (before : run img table data k s = some v) (j : Nat) :
    run img table data (k+j) s = run img table data j v := by
  induction j with
  | zero => exact before
  | succ j ih => rw [Nat.add_succ,run,ih]; rfl

theorem enter (head : Head img got pc) (h : table got = some ptr) (di ax r12 : Nat) :
    run img table data 2 (.live ⟨img.entry,di,ax,r12,none⟩) =
      some (.live ⟨pc+7,di,ptr,r12,some (img.entry+5)⟩) := by
  obtain ⟨_,_,_,_,_,_,call,target,_,_,_,_,_,_,_,mov,mode,rel,_⟩ := head
  simp [run,step,guard,call,target,mov,mode,rel,h]

theorem leave (head : Head img got pc) (di x r12 : Nat) :
    run img table data 3 (.live ⟨img.entry+5,di,x,r12,none⟩) = some (.exited (x%256)) := by
  obtain ⟨_,_,_,_,_,_,_,_,arg,mode,number,imm,syscall,sys,_⟩ := head
  simp [run,step,guard,Nat.add_assoc,arg,mode,number,imm,syscall,sys]

theorem load_return (head : Head img got pc) (tail : Tail img pc off)
    (operand : data (ptr+off) = some n) (di r12 saved : Nat) :
    run img table data 2 (.live ⟨pc+7,di,ptr,r12,some saved⟩) =
      some (.live ⟨saved,di,n,r12,none⟩) := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,_,mov⟩ := head
  rcases tail with ⟨mode,rfl,ret,_⟩ | ⟨mode,disp,small,ret,_⟩ | ⟨mode,disp,large,ret,_⟩
  · rw [Nat.add_zero] at operand
    simp [run,step,guard,Nat.add_assoc,mov,mode,ret,operand]
  · simp [run,step,guard,Nat.add_assoc,mov,mode,disp,small,ret,operand]
  · simp [run,step,guard,Nat.add_assoc,mov,mode,disp,large,ret,operand]

theorem execute (code : Code img got off) (h : table got = some ptr)
    (read : data (ptr+off) = some n) : Execution img table data n := by
  intro di ax r12
  obtain ⟨pc,head,tail⟩ := code
  have entered := enter (data := data) head h di ax r12
  have returned := (run_add entered 2).trans
    (load_return head tail read di r12 (img.entry+5))
  exact ⟨returned,(run_add returned 3).trans (leave head di n r12)⟩

theorem Execution.observation_iff (ok : Execution img table data n) {value status : Nat} :
    Observation img table data value status ↔ value = n ∧ status = n%256 := by
  constructor
  · rintro ⟨di,ax,r12,r,ret,eq,stop⟩
    obtain ⟨returned,exited⟩ := ok di ax r12
    cases Cpu.live.inj (Option.some.inj (ret.symm.trans returned))
    exact ⟨eq.symm,Cpu.exited.inj (Option.some.inj (stop.symm.trans exited))⟩
  · rintro ⟨rfl,rfl⟩
    obtain ⟨returned,exited⟩ := ok 0 0 0
    exact ⟨0,0,0,_,returned,rfl,exited⟩


end AbiLean.ExportCPU
