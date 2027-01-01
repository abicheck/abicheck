/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayCPU
import AbiLean.RelayInstructions

/-!
# PIC data access through two relocated words

The same decoder runs in either library. The PC selects a mapped image.
A RIP-relative 64-bit load obtains the address of an exported pointer,
another 64-bit load obtains its value, and a 32-bit read supplies EAX.
The second provider reads from the caller's record. Both 32-bit reads
use one address-indexed operand map, separate from the pointer words.
-/
namespace AbiLean.DataCPU
open DsoCall (Words)
open GnuImage (Image read executable)
open NeededMachine (Regs Cpu relative result)
open RelayCPU (Body tick run run_add)
open RelayFiles (Frame Caller placedMemory placed_relative)

abbrev Left (img : Image) (pc size got : Nat) : Prop :=
  size = 13 ∧ pc + size ≤ 4096 ∧ executable img pc size = true ∧
  read img pc 1 = some [0x48] ∧ read img (pc+1) 2 = some [0x8b,0x05] ∧
  relative (read img) (pc+3) = some got ∧
  read img (pc+7) 1 = some [0x48] ∧ read img (pc+8) 2 = some [0x8b,0] ∧
  read img (pc+10) 1 = some [0x8b] ∧ read img (pc+11) 1 = some [0] ∧
  read img (pc+12) 1 = some [0xc3]

abbrev Right (img : Image) (pc size : Nat) : Prop :=
  size = 4 ∧ pc + size ≤ 4096 ∧ executable img pc size = true ∧
  read img pc 1 = some [0x8b] ∧ read img (pc+1) 1 = some [0x47] ∧
  read img (pc+2) 1 = some [4] ∧ read img (pc+3) 1 = some [0xc3]

abbrev Placed (bl br : Nat) : Prop :=
  DsoCall.Bias bl ∧ DsoCall.Bias br ∧ (bl+8192 ≤ br ∨ br+8192 ≤ bl)

/-- Local instruction offset is computed from the absolute PC by body.
Only these MOV encodings and RET are supported. The memory maps supply
the respective 64-bit and 32-bit operands at absolute addresses. -/
private def instr (img : Image) (base pc : Nat) (words data : Words) (r : Regs) : Option Regs := do
  match ← read img pc 1 with
  | [0x48] =>
    match ← read img (pc+1) 2 with
    | [0x8b,0x05] =>
      let got ← relative (placedMemory img base) (r.pc+3)
      let value ← words got
      return { r with pc := r.pc+7, ax := value }
    | [0x8b,0] =>
      let value ← words r.ax
      return { r with pc := r.pc+3, ax := value }
    | _ => none
  | [0x8b] =>
    match ← read img (pc+1) 1 with
    | [0] =>
      let value ← data r.ax
      return { r with pc := r.pc+2, ax := value }
    | [0x47] =>
      let [off] ← read img (pc+2) 1 | none
      guard (off.toNat < 128)
      let value ← data (r.di + off.toNat)
      return { r with pc := r.pc+3, ax := value }
    | _ => none
  | [0xc3] =>
    let ret ← r.saved
    return { r with pc := ret, saved := none }
  | _ => none

def body (left right : Image) (bl br : Nat) (words data : Words) : Body := fun r =>
  if bl ≤ r.pc ∧ r.pc < bl + 4096 then instr left bl (r.pc-bl) words data r
  else if br ≤ r.pc ∧ r.pc < br + 4096 then instr right br (r.pc-br) words data r
  else none

def Execution (app : Image) (f : Frame) (provider : Body) (words : Words) (x y : Nat) : Prop :=
  ∀ di ax r12,
    let start := Cpu.live ⟨app.entry,di,ax,r12,none⟩
    run app words provider 7 start = some (.live ⟨app.entry+12,f.ptr,x,r12,none⟩) ∧
    run app words provider 13 start = some (.live ⟨app.entry+27,f.ptr,y,x,none⟩) ∧
    run app words provider 18 start = some (.exited (result x y % 256))

variable {app left right : Image} {f : Frame} {bl br pcA sizeA pcB sizeB got : Nat}
  {slot ptr x y : Nat} {words data : Words} {provider : Body}

private theorem left_tick (placed : Placed bl br) (pc di ax r12 saved : Nat)
    (fit : pc < 4096) :
    tick app words (body left right bl br words data)
      (.live ⟨bl+pc,di,ax,r12,some saved⟩) =
    (instr left bl pc words data ⟨bl+pc,di,ax,r12,some saved⟩).map Cpu.live := by
  have lo := placed.1.1
  simp only [tick,if_neg (show ¬ bl+pc < 0x402000 by omega),body,
    if_pos (show bl ≤ bl+pc ∧ bl+pc < bl + 4096 by omega),Nat.add_sub_cancel_left]

private theorem right_tick (placed : Placed bl br) (pc di ax r12 saved : Nat)
    (fit : pc < 4096) :
    tick app words (body left right bl br words data)
      (.live ⟨br+pc,di,ax,r12,some saved⟩) =
    (instr right br pc words data ⟨br+pc,di,ax,r12,some saved⟩).map Cpu.live := by
  have lo := placed.2.1.1
  have sep := placed.2.2
  simp only [tick,if_neg (show ¬ br+pc < 0x402000 by omega),body,
    if_neg (show ¬(bl ≤ br+pc ∧ br+pc < bl + 4096) by omega),
    if_pos (show br ≤ br+pc ∧ br+pc < br + 4096 by omega),Nat.add_sub_cancel_left]

/-- RAX passes through the two addresses before EAX receives the field. -/
theorem load_path (first : Left left pcA sizeA got) (placed : Placed bl br)
    (g : words (bl+got) = some slot) (p : words slot = some ptr) (xv : data ptr = some x)
    (di ax r12 saved : Nat) :
    let start := Cpu.live ⟨bl+pcA,di,ax,r12,some saved⟩
    let runA := run app words (body left right bl br words data)
    runA 1 start = some (.live ⟨bl+(pcA+7),di,slot,r12,some saved⟩) ∧
    runA 2 start = some (.live ⟨bl+(pcA+10),di,ptr,r12,some saved⟩) ∧
    runA 3 start = some (.live ⟨bl+(pcA+12),di,x,r12,some saved⟩) ∧
    runA 4 start = some (.live ⟨saved,di,x,r12,none⟩) := by
  obtain ⟨size,limit,_,a,b,rel,c,d,e,h,ret⟩ := first
  have abs := placed_relative bl rel
  let start := Cpu.live ⟨bl+pcA,di,ax,r12,some saved⟩
  let runA := run app words (body left right bl br words data)
  have one : runA 1 start = some (.live ⟨bl+(pcA+7),di,slot,r12,some saved⟩) := by
    change tick app words (body left right bl br words data)
      (.live ⟨bl+pcA,di,ax,r12,some saved⟩) = _
    rw [left_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,a,b,bind,Option.bind,pure,Nat.add_assoc,abs,g,Option.map]
  have two : runA 2 start = some (.live ⟨bl+(pcA+10),di,ptr,r12,some saved⟩) := by
    change (runA 1 start).bind _ = _
    rw [one,Option.some_bind,left_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,c,d,bind,Option.bind,pure,Nat.add_assoc,Nat.reduceAdd,p,Option.map]
  have three : runA 3 start = some (.live ⟨bl+(pcA+12),di,x,r12,some saved⟩) := by
    change (runA 2 start).bind _ = _
    rw [two,Option.some_bind,left_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,e,h,bind,Option.bind,pure,Nat.add_assoc,Nat.reduceAdd,xv,Option.map]
  refine ⟨one,two,three,?_⟩
  change (runA 3 start).bind _ = _
  rw [three,Option.some_bind,left_tick placed _ _ _ _ _ (by omega)]
  simp only [instr,ret,bind,Option.bind,pure,Option.map]

theorem read_record (second : Right right pcB sizeB) (placed : Placed bl br)
    (yv : data (f.ptr+4) = some y) (ax r12 saved : Nat) :
    run app words (body left right bl br words data) 2
      (.live ⟨br+pcB,f.ptr,ax,r12,some saved⟩) =
      some (.live ⟨saved,f.ptr,y,r12,none⟩) := by
  obtain ⟨size,limit,_,a,b,c,ret⟩ := second
  have one : tick app words (body left right bl br words data)
      (.live ⟨br+pcB,f.ptr,ax,r12,some saved⟩) =
      some (.live ⟨br+(pcB+3),f.ptr,y,r12,some saved⟩) := by
    rw [right_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,a,b,c,bind,Option.bind,pure,guard,if_pos (show (4 : Nat) < 128 by decide),
      show (4 : UInt8).toNat = 4 by rfl,Nat.add_assoc,yv,Option.map]
  rw [run,run,run,Option.some_bind,one,Option.some_bind,right_tick placed _ _ _ _ _ (by omega)]
  simp only [instr,ret,bind,Option.bind,pure,Option.map]

theorem execute (code : Caller app f)
    (first : Left left pcA sizeA got) (second : Right right pcB sizeB)
    (placed : Placed bl br)
    (a : words f.left.got = some (bl+pcA)) (b : words f.right.got = some (br+pcB))
    (g : words (bl+got) = some slot) (p : words slot = some ptr)
    (xv : data ptr = some x) (yv : data (f.ptr+4) = some y) :
    Execution app f (body left right bl br words data) words x y := by
  intro di ax r12
  let cpu := body left right bl br words data
  let start := Cpu.live ⟨app.entry,di,ax,r12,none⟩
  have entryA := RelayCPU.enters_first (body := cpu) code a di ax r12
  have retA : run app words cpu 7 start = some (.live ⟨app.entry+12,f.ptr,x,r12,none⟩) :=
    (run_add entryA 4).trans
      (load_path (app := app) (right := right) first placed g p xv f.ptr ax r12 (app.entry+12)).2.2.2
  have entryB := (run_add retA 4).trans (RelayCPU.enters_second code b x r12)
  have retB : run app words cpu 13 start = some (.live ⟨app.entry+27,f.ptr,y,x,none⟩) :=
    (run_add entryB 2).trans (read_record (f := f) second placed yv x x (app.entry+27))
  exact ⟨retA,retB,(run_add retB 5).trans (RelayCPU.exits code x y)⟩

theorem Execution.project (ok : Execution app f provider words x y) :
    RelayCPU.Execution app words provider f.ptr (.returned x y) :=
  fun di ax r12 => ⟨7,6,ok di ax r12⟩

/-- Observe registers immediately after the second return, then the exit.
No symbol, address, operand or proposed data layout is part of this test. -/
def Observation (app : Image) (words : Words) (provider : Body) (x y status : Nat) : Prop :=
  ∃ di ax r12 r,
    let start := Cpu.live ⟨app.entry,di,ax,r12,none⟩
    run app words provider 13 start = some (.live r) ∧ r.r12 = x ∧ r.ax = y ∧
    run app words provider 18 start = some (.exited status)

theorem Execution.observation_iff (ok : Execution app f provider words x y)
    {u v status : Nat} :
    Observation app words provider u v status ↔
      u = x ∧ v = y ∧ status = result x y % 256 := by
  constructor
  · rintro ⟨di,ax,r12,r,live,a,b,done⟩
    obtain ⟨_,second,exit⟩ := ok di ax r12
    cases Cpu.live.inj (Option.some.inj (live.symm.trans second))
    exact ⟨a.symm,b.symm,Cpu.exited.inj (Option.some.inj (done.symm.trans exit))⟩
  · rintro ⟨rfl,rfl,rfl⟩
    obtain ⟨_,second,exit⟩ := ok 0 0 0
    exact ⟨0,0,0,_,second,rfl,rfl,exit⟩

theorem Observation.unique {u v status code : Nat}
    (left : Observation app words provider x y status)
    (right : Observation app words provider u v code)
    {a b : Nat} (ok : Execution app f provider words a b) :
    x = u ∧ y = v ∧ status = code := by
  obtain ⟨rfl,rfl,rfl⟩ := ok.observation_iff.mp left
  exact (ok.observation_iff.mp right).imp Eq.symm (fun h => ⟨h.1.symm,h.2.symm⟩)

end AbiLean.DataCPU
