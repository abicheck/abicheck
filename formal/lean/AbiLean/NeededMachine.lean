/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededBinding

/-!
# Two eager PLT calls on one record

The immutable application memory includes the file's initial GOT. Execution
uses the relocated words instead. Both libraries are read at link-time VAs.
The stack is isolated and holds at most one saved continuation. All addresses
lie in the low canonical half. This models the listed instructions only.
-/
namespace AbiLean.NeededMachine
open DsoLoad (Bytes)
open DsoCall (Words)
open ElfCall (Memory)

inductive Inst where
  | lea (ptr : Nat)
  | call (plt : Nat)
  | jump (slot : Nat)
  | mov (off width : Nat)
  | ret | save | shift | add | arg | number | syscall
  deriving DecidableEq, Repr

/-- Sign-extend disp32 relative to the instruction end. Reject underflow. -/
def relative (mem : Memory) (field : Nat) : Option Nat := do
  let d ← ElfCall.word mem field
  let sum := field + 4 + d
  if d < 2^31 then return sum
  guard (2^32 ≤ sum)
  return sum - 2^32

def caller (mem : Memory) (pc : Nat) : Option Inst := do
  match ← mem pc 1 with
  | [0x48] =>
    guard (mem (pc+1) 2 = some [0x8d,0x3d])
    return .lea (← relative mem (pc+3))
  | [0xe8] => return .call (← relative mem (pc+1))
  | [0xff] =>
    guard (mem (pc+1) 1 = some [0x25])
    return .jump (← relative mem (pc+2))
  | [0x41] =>
    if mem (pc+1) 2 = some [0x89,0xc4] then return .save
    guard (mem (pc+1) 3 = some [0xc1,0xe4,4])
    return .shift
  | [0x44] =>
    guard (mem (pc+1) 2 = some [1,0xe0])
    return .add
  | [0x89] =>
    guard (mem (pc+1) 1 = some [0xc7])
    return .arg
  | [0xb8] =>
    guard (ElfCall.word mem (pc+1) = some 60)
    return .number
  | [0x0f] =>
    guard (mem (pc+1) 1 = some [5])
    return .syscall
  | _ => none

def reader (lib : Memory) (pc : Nat) : Option Inst := do
  match ← ElfCall.fetch lib pc with
  | .mov off width => return .mov off width
  | .ret => return .ret
  | _ => none

def initial (app : Memory) (slot : Nat) : Option Nat := do
  let raw ← app slot 8
  guard (raw.length = 8)
  return DsoLoad.littleEndian raw

def shifted (value : Nat) : Nat := value * 16 % 2^32
def result (a b : Nat) : Nat := (b + shifted a) % 2^32

structure Observation where
  ptr : Nat
  pltA : Nat
  pltB : Nat
  offA : Nat
  widthA : Nat
  offB : Nat
  widthB : Nat
  first : Nat
  second : Nat
  status : Nat
  deriving DecidableEq, Repr

def extract (app : Memory) (entry : Nat) (libA libB : Memory)
    (symA symB : Nat) : Option Observation := do
  let .lea ptr ← caller app entry | none
  let .call pltA ← caller app (entry+7) | none
  let .call pltB ← caller app (entry+22) | none
  let .mov offA widthA ← reader libA symA | none
  let .mov offB widthB ← reader libB symB | none
  let first ← ElfCall.word app (ptr+offA)
  let second ← ElfCall.word app (ptr+offB)
  return ⟨ptr,pltA,pltB,offA,widthA,offB,widthB,first,second,result first second % 256⟩

/-- A slot is identified by the actual indirect jump, independently of
its position in the relocation vector. The raw target is the PLT tail. -/
abbrev Site (app : Memory) (pc ptr plt slot : Nat) : Prop :=
  caller app pc = some (.lea ptr) ∧ caller app (pc+7) = some (.call plt) ∧
  caller app plt = some (.jump slot) ∧ initial app slot = some (plt+6) ∧
  0x400000 ≤ plt ∧ plt+6 ≤ 0x401000 ∧
  0x401000 ≤ slot ∧ slot+8 ≤ 0x402000 ∧ slot % 8 = 0

abbrev Leaf (app lib : Memory) (ptr sym size off width value : Nat) : Prop :=
  reader lib sym = some (.mov off width) ∧ reader lib (sym+width) = some .ret ∧
  ElfCall.word app (ptr+off) = some value ∧ size = width+1 ∧ sym+size ≤ 4096 ∧
  off+4 ≤ 8

abbrev Shape (app : Memory) (entry : Nat) (libA libB : Memory)
    (slotA slotB symA sizeA symB sizeB : Nat) (o : Observation) : Prop :=
  Site app entry o.ptr o.pltA slotA ∧ Site app (entry+15) o.ptr o.pltB slotB ∧
  Leaf app libA o.ptr symA sizeA o.offA o.widthA o.first ∧
  Leaf app libB o.ptr symB sizeB o.offB o.widthB o.second ∧
  caller app (entry+12) = some .save ∧ caller app (entry+27) = some .shift ∧
  caller app (entry+31) = some .add ∧ caller app (entry+34) = some .arg ∧
  caller app (entry+36) = some .number ∧ caller app (entry+41) = some .syscall ∧
  slotA ≠ slotB ∧ 0x400000 ≤ entry ∧ entry+43 ≤ 0x401000 ∧
  0x400000 ≤ o.ptr ∧ o.ptr+8 ≤ 0x401000 ∧ o.ptr % 4 = 0 ∧
  o.status = result o.first o.second % 256

def check (app : Memory) (entry : Nat) (libA libB : Memory)
    (slotA slotB symA sizeA symB sizeB : Nat) : Option Observation := do
  let o ← extract app entry libA libB symA symB
  if Shape app entry libA libB slotA slotB symA sizeA symB sizeB o then some o else none

variable {app libA libB : Memory} {entry slotA slotB symA sizeA symB sizeB : Nat}
  {o : Observation}

theorem check_iff :
    check app entry libA libB slotA slotB symA sizeA symB sizeB = some o ↔
    Shape app entry libA libB slotA slotB symA sizeA symB sizeB o := by
  constructor
  · intro h
    obtain ⟨x,_,test⟩ := Option.bind_eq_some.mp h
    split at test
    · cases test
      assumption
    · contradiction
  · intro shape
    have unique : extract app entry libA libB symA symB = some o := by
      obtain ⟨⟨ptr,a,_⟩,⟨_,b,_⟩,⟨ma,_,va,_⟩,⟨mb,_,vb,_⟩,
        _,_,_,_,_,_,_,_,_,_,_,_,status⟩ := shape
      change caller app (entry+22) = some (.call o.pltB) at b
      simp [extract,ptr,a,b,ma,mb,va,vb,← status]
    simp only [check,unique,bind,Option.bind,if_pos shape]

/-- A shared provider can supply both symbols. Distinct mappings must be
disjoint, and two references to one mapping must agree on its contents. -/
def Admissible (a b : Memory) (ba bb : Nat) : Prop :=
  DsoCall.Bias ba ∧ DsoCall.Bias bb ∧
  (ba + 8192 ≤ bb ∨ bb + 8192 ≤ ba ∨ (ba = bb ∧ a = b))

/-- Dispatch by the relocated PC, never by the ordinal of a call. -/
def code (app a b : Memory) (ba bb pc : Nat) : Option Inst :=
  if pc < 0x402000 then caller app pc
  else if ba ≤ pc ∧ pc < ba+4096 then reader a (pc-ba)
  else if bb ≤ pc ∧ pc < bb+4096 then reader b (pc-bb)
  else none

variable {biasA biasB : Nat} {words : Words}

private theorem codeA (h : Admissible libA libB biasA biasB) {pc : Nat} (lo : pc < 4096) :
    code app libA libB biasA biasB (biasA+pc) = reader libA pc := by
  have a := h.1.1
  rw [code, if_neg (by omega), if_pos (by omega), Nat.add_sub_cancel_left]

private theorem codeB (h : Admissible libA libB biasA biasB) {pc : Nat} (lo : pc < 4096) :
    code app libA libB biasA biasB (biasB+pc) = reader libB pc := by
  have b := h.2.1.1
  rcases h.2.2 with separate | separate | ⟨rfl,rfl⟩
  · rw [code, if_neg (by omega), if_neg (by omega), if_pos (by omega), Nat.add_sub_cancel_left]
  · rw [code, if_neg (by omega), if_neg (by omega), if_pos (by omega), Nat.add_sub_cancel_left]
  · exact codeA h lo

structure Regs where
  pc : Nat
  di : Nat
  ax : Nat
  r12 : Nat
  saved : Option Nat
  deriving DecidableEq, Repr

inductive Cpu where
  | live (registers : Regs)
  | exited (status : Nat)
  deriving DecidableEq, Repr

def step (app libA libB : Memory) (biasA biasB : Nat) (words : Words) : Cpu → Option Cpu
  | .exited _ => none
  | .live r => do
    match ← code app libA libB biasA biasB r.pc with
    | .lea p => return .live {r with pc := r.pc+7, di := p}
    | .call plt =>
      guard (r.saved = none)
      return .live {r with pc := plt, saved := some (r.pc+5)}
    | .jump slot =>
      let dest ← words slot
      return .live {r with pc := dest}
    | .mov off width =>
      let value ← ElfCall.word app (r.di+off)
      return .live {r with pc := r.pc+width, ax := value}
    | .ret =>
      let addr ← r.saved
      return .live {r with pc := addr, saved := none}
    | .save => return .live {r with pc := r.pc+3, r12 := r.ax}
    | .shift => return .live {r with pc := r.pc+4, r12 := shifted r.r12}
    | .add => return .live {r with pc := r.pc+3, ax := (r.ax + r.r12) % 2^32}
    | .arg => return .live {r with pc := r.pc+2, di := r.ax}
    | .number => return .live {r with pc := r.pc+5, ax := 60}
    | .syscall =>
      guard (r.ax = 60)
      return .exited (r.di % 256)

def run (app libA libB : Memory) (biasA biasB : Nat) (words : Words) : Nat → Cpu → Option Cpu
  | 0, s => some s
  | n+1, s => (run app libA libB biasA biasB words n s).bind (step app libA libB biasA biasB words)

structure Execution (app : Memory) (entry : Nat) (libA libB : Memory)
    (slotA slotB symA symB biasA biasB : Nat) (words : Words) (o : Observation) : Prop where
  slots : words slotA = some (biasA+symA) ∧ words slotB = some (biasB+symB)
  enteredA : ∀ di ax r12,
    run app libA libB biasA biasB words 3 (.live ⟨entry,di,ax,r12,none⟩) =
      some (.live ⟨biasA+symA,o.ptr,ax,r12,some (entry+12)⟩)
  returnedA : ∀ di ax r12,
    run app libA libB biasA biasB words 5 (.live ⟨entry,di,ax,r12,none⟩) =
      some (.live ⟨entry+12,o.ptr,o.first,r12,none⟩)
  enteredB : ∀ di ax r12,
    run app libA libB biasA biasB words 9 (.live ⟨entry,di,ax,r12,none⟩) =
      some (.live ⟨biasB+symB,o.ptr,o.first,o.first,some (entry+27)⟩)
  returnedB : ∀ di ax r12,
    run app libA libB biasA biasB words 11 (.live ⟨entry,di,ax,r12,none⟩) =
      some (.live ⟨entry+27,o.ptr,o.second,o.first,none⟩)
  combined : ∀ di ax r12,
    run app libA libB biasA biasB words 13 (.live ⟨entry,di,ax,r12,none⟩) =
      some (.live ⟨entry+34,o.ptr,result o.first o.second,shifted o.first,none⟩)
  exited : ∀ di ax r12,
    run app libA libB biasA biasB words 16 (.live ⟨entry,di,ax,r12,none⟩) =
      some (.exited o.status)

theorem execute (ok : check app entry libA libB slotA slotB symA sizeA symB sizeB = some o)
    (regions : Admissible libA libB biasA biasB)
    (gotA : words slotA = some (biasA+symA)) (gotB : words slotB = some (biasB+symB)) :
    Execution app entry libA libB slotA slotB symA symB biasA biasB words o := by
  obtain ⟨⟨leaA,callA,jumpA,_,_,hiA,_⟩,⟨leaB,callB,jumpB,_,_,hiB,_⟩,
    ⟨movA,retA,readA,sizeEqA,endA,_⟩,⟨movB,retB,readB,sizeEqB,endB,_⟩,
    save,shift,add,arg,num,sys,_,_,stop,_,_,_,status⟩ := check_iff.mp ok
  let fetch := code app libA libB biasA biasB
  have localCode {pc : Nat} {i : Inst} (h : caller app pc = some i) (bound : pc < 0x402000) :
      fetch pc = some i := by simp [fetch,code,bound,h]
  have la := localCode leaA (by omega)
  have ca := localCode callA (by omega)
  have ja := localCode jumpA (by omega)
  have lb := localCode leaB (by omega)
  have cb := localCode callB (by omega)
  have jb := localCode jumpB (by omega)
  have sv := localCode save (by omega)
  have sh := localCode shift (by omega)
  have plus := localCode add (by omega)
  have arg' := localCode arg (by omega)
  have num' := localCode num (by omega)
  have sys' := localCode sys (by omega)
  have ma := (codeA (app := app) regions (pc := symA) (by omega)).trans movA
  have ra := (codeA (app := app) regions (pc := symA + o.widthA) (by omega)).trans retA
  have mb := (codeB (app := app) regions (pc := symB) (by omega)).trans movB
  have rb := (codeB (app := app) regions (pc := symB + o.widthB) (by omega)).trans retB
  simp only [fetch, Nat.add_assoc] at la ca ja lb cb jb sv sh plus arg' num' sys'
  refine ⟨⟨gotA,gotB⟩, ?_, ?_, ?_, ?_, ?_, ?_⟩ <;> intro di ax r12 <;>
    simp [run, step, guard, Nat.add_assoc, la, ca, ja, gotA, ma, ra, readA, sv,
      lb, cb, jb, gotB, mb, rb, readB, sh, plus, arg', num', sys', status, result]

end AbiLean.NeededMachine
