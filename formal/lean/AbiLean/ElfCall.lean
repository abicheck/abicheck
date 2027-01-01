/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvAccessProjection

/-!
# Direct SysV call on an immutable image

Instruction fetch and the four-byte operand read use absolute addresses.
A separate recognizer extracts a leaf and a record for the existing model.
Neither the machine nor the recognizer accepts symbol names or debug info.
-/
namespace AbiLean.ElfCall
open SysvAccessProjection

abbrev Memory := Nat → Nat → Option Bytes

inductive Inst where
  | lea (address : Nat)
  | call (target : Nat)
  | mov (displacement width : Nat)
  | ret | arg | number | syscall
  deriving DecidableEq, Repr

/-- This fragment supports positive and zero rel32 only. -/
def word (mem : Memory) (addr : Nat) : Option Nat := do
  let bs ← mem addr 4
  load32 bs 0

def forward (mem : Memory) (addr : Nat) : Option Nat := do
  let d ← word mem addr
  guard (d < 2^31)
  return addr + 4 + d

/-- Decode only instructions of the straight-line caller and its leaf.
The address after a relative instruction is the base for its displacement. -/
def fetch (mem : Memory) (pc : Nat) : Option Inst := do
  let op ← mem pc 1
  match op with
  | [0x48] =>
    guard (mem (pc+1) 2 = some [0x8d,0x3d])
    return .lea (← forward mem (pc+3))
  | [0xe8] => return .call (← forward mem (pc+1))
  | [0x8b] =>
    let mode ← mem (pc+1) 1
    match mode with
    | [7] => return .mov 0 2
    | [0x47] =>
      let [d] ← mem (pc+2) 1 | none
      guard (d.toNat < 128)
      return .mov d.toNat 3
    | _ => none
  | [0xc3] => return .ret
  | [0x89] =>
    guard (mem (pc+1) 1 = some [0xc7])
    return .arg
  | [0xb8] =>
    guard (word mem (pc+1) = some 60)
    return .number
  | [0x0f] =>
    guard (mem (pc+1) 1 = some [5])
    return .syscall
  | _ => none

/-- A single live word of stack suffices for this non-nesting call.
RSP is represented relative to the initial pointer. No stack aliases. -/
structure Regs where
  pc : Nat
  di : Nat
  ax : Nat
  saved : Option Nat
  deriving DecidableEq, Repr

def rsp (sp : Nat) (r : Regs) : Nat := if r.saved.isSome then sp - 8 else sp

inductive Cpu where
  | live (regs : Regs)
  | exited (status : Nat)
  deriving DecidableEq, Repr

def step (mem : Memory) : Cpu → Option Cpu
  | .exited _ => none
  | .live r => do
    let i ← fetch mem r.pc
    match i with
    | .lea ptr => return .live { r with pc := r.pc+7, di := ptr }
    | .call target =>
      guard (r.saved = none)
      return .live { r with pc := target, saved := some (r.pc+5) }
    | .mov off width =>
      let value ← word mem (r.di + off)
      return .live { r with pc := r.pc+width, ax := value }
    | .ret =>
      let addr ← r.saved
      return .live { r with pc := addr, saved := none }
    | .arg => return .live { r with pc := r.pc+2, di := r.ax }
    | .number => return .live { r with pc := r.pc+5, ax := 60 }
    | .syscall =>
      guard (r.ax = 60)
      return .exited (r.di % 256)

def run (mem : Memory) : Nat → Cpu → Option Cpu
  | 0, s => some s
  | n+1, s => (step mem s).bind (run mem n)

/-- A candidate is entirely recoverable from the entry point and memory.
There is no input for the expected value or even the record address. -/
structure Reading where
  ptr : Nat
  target : Nat
  width : Nat
  code : Bytes
  record : Bytes
  off : Nat
  value : Nat
  deriving DecidableEq, Repr

def extract (mem : Memory) (entry : Nat) : Option Reading := do
  let .lea ptr ← fetch mem entry | none
  let .call target ← fetch mem (entry+7) | none
  let .mov off width ← fetch mem target | none
  let code ← mem target (width+1)
  let record ← mem ptr 8
  let value ← word mem (ptr+off)
  return ⟨ptr,target,width,code,record,off,value⟩

/-- Local conditions only. The straight-line exit sequence is checked
at the caller's continuation. No execution result is assumed. -/
abbrev Local (mem : Memory) (entry : Nat) (r : Reading) : Prop :=
  fetch mem entry = some (.lea r.ptr) ∧
  fetch mem (entry+7) = some (.call r.target) ∧
  fetch mem r.target = some (.mov r.off r.width) ∧
  word mem (r.ptr+r.off) = some r.value ∧
  fetch mem (r.target+r.width) = some .ret ∧
  fetch mem (entry+12) = some .arg ∧
  fetch mem (entry+14) = some .number ∧
  fetch mem (entry+19) = some .syscall ∧
  mem r.target (r.width+1) = some r.code ∧
  mem r.ptr 8 = some r.record ∧
  r.ptr % 4 = 0 ∧ r.off + 4 ≤ 8

def recognize (mem : Memory) (entry : Nat) : Option Reading := do
  let r ← extract mem entry
  if Local mem entry r then some r else none

theorem recognize_iff (mem : Memory) (entry : Nat) (r : Reading) :
    recognize mem entry = some r ↔ Local mem entry r := by
  constructor
  · intro h
    cases e : extract mem entry with
    | none => simp [recognize,e] at h
    | some x =>
      by_cases ok : Local mem entry x
      · have eq : x = r := by
          simp only [recognize,e,bind,Option.bind,if_pos ok,Option.some.injEq] at h
          exact h
        exact eq ▸ ok
      · simp [recognize,e,ok] at h
  · intro ok
    have unique : extract mem entry = some r := by
      obtain ⟨a,b,c,d,_,_,_,_,code,record,_⟩ := ok
      simp [extract,a,b,c,code,record,d]
    simp only [recognize,unique,bind,Option.bind,if_pos ok]

/-- An arbitrary initial DI and AX both disappear before the result is
observed. The two-step endpoint carries the actual saved return address. -/
structure Execution (mem : Memory) (entry : Nat) (r : Reading) : Prop where
  called : ∀ di ax, run mem 2 (.live ⟨entry,di,ax,none⟩) =
    some (.live ⟨r.target,r.ptr,ax,some (entry+12)⟩)
  returned : ∀ di ax, run mem 4 (.live ⟨entry,di,ax,none⟩) =
    some (.live ⟨entry+12,r.ptr,r.value,none⟩)
  exited : ∀ di ax, run mem 7 (.live ⟨entry,di,ax,none⟩) =
    some (.exited (r.value % 256))

theorem execute {mem : Memory} {entry : Nat} {r : Reading} (ok : Local mem entry r) :
    Execution mem entry r := by
  obtain ⟨a,b,c,d,e,f,g,h,_⟩ := ok
  constructor <;> intro di ax <;>
    simp [run,step,a,b,c,d,e,f,g,h,guard, Nat.add_assoc]

end AbiLean.ElfCall
