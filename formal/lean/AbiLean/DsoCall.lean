/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ElfProjection

/-!
# From a relocated JUMP_SLOT to the caller's continuation

A single aligned slot is updated at word granularity before control reaches
the executable. The PLT instruction computes its own slot address. The
reader uses the caller's object. Only code fetches move to the shared object.
-/
namespace AbiLean.DsoCall
open ElfCall SysvAccessProjection
open ElfLoad (Image window)

/-- Aligned words of the writable mapping, addressed in bytes. -/
abbrev Words := Nat → Option Nat

def relocate (before : Words) (slot bias value : Nat) : Words :=
  fun addr => if addr = slot then some (bias + value) else before addr

theorem relocation (before : Words) (slot bias value : Nat) :
    relocate before slot bias value slot = some (bias + value) ∧
    ∀ addr, addr ≠ slot → relocate before slot bias value addr = before addr :=
  ⟨if_pos rfl, fun _ ne => if_neg ne⟩

/-- Nonnegative RIP-relative displacement in FF 25 disp32. -/
def indirect (mem : Memory) (pc : Nat) : Option Nat := do
  guard (mem pc 1 = some [0xff])
  guard (mem (pc+1) 1 = some [0x25])
  forward mem (pc+2)

def transfer (mem : Memory) (table : Words) (r : Regs) : Option Cpu := do
  let slot ← indirect mem r.pc
  let target ← table slot
  return .live {r with pc := target}

/-- The caller uses the static machine plus an indirect jump. In the DSO
the code address is normalized by its load bias. RET pops the single
continuation saved by CALL. A PLT jump must leave that word untouched. -/
def step (caller library : Memory) (table : Words) (bias : Nat) : Cpu → Option Cpu
  | .exited _ => none
  | .live r =>
    if r.pc < bias then
      (ElfCall.step caller (.live r)).orElse (fun _ => transfer caller table r)
    else do
      let op ← fetch library (r.pc - bias)
      match op with
      | .mov d width =>
        let x ← ElfCall.word caller (r.di+d)
        return .live {r with pc := r.pc+width, ax := x}
      | .ret =>
        let addr ← r.saved
        return .live {r with pc := addr, saved := none}
      | _ => none

def run (caller library : Memory) (table : Words) (bias : Nat) : Nat → Cpu → Option Cpu
  | 0, s => some s
  | n+1, s => (step caller library table bias s).bind (run caller library table bias n)

/-- Leave the low executable and its data page below the DSO. -/
def Bias (b : Nat) : Prop := 0x402000 ≤ b ∧ b % 4096 = 0 ∧ b + 8192 ≤ 2^47

structure Observation where
  plt : Nat
  leaf : Reading
  deriving Repr, DecidableEq

/-- The PLT is found via the caller. The leaf address is the definition's
link-time st_value. Its load displacement is decoded from the DSO. -/
def extract (c d : Image) (symbol : Nat) : Option Observation := do
  let .lea ptr ← fetch (window c) c.entry | none
  let .call plt ← fetch (window c) (c.entry+7) | none
  let .mov off width ← fetch (window d) symbol | none
  let code ← window d symbol (width+1)
  let record ← window c ptr 8
  let value ← ElfCall.word (window c) (ptr+off)
  return ⟨plt,ptr,symbol,width,code,record,off,value⟩

/-- Only local decode and mapping checks. In particular the GOT entry's
contents, execution trace and expected result are not certificate inputs. -/
abbrev Shape (c d : Image) (got symbol size : Nat) (o : Observation) : Prop :=
  fetch (window c) c.entry = some (.lea o.leaf.ptr) ∧
  fetch (window c) (c.entry+7) = some (.call o.plt) ∧
  indirect (window c) o.plt = some got ∧
  o.leaf.target = symbol ∧
  fetch (window d) symbol = some (.mov o.leaf.off o.leaf.width) ∧
  ElfCall.word (window c) (o.leaf.ptr+o.leaf.off) = some o.leaf.value ∧
  fetch (window d) (symbol+o.leaf.width) = some .ret ∧
  fetch (window c) (c.entry+12) = some .arg ∧
  fetch (window c) (c.entry+14) = some .number ∧
  fetch (window c) (c.entry+19) = some .syscall ∧
  window d symbol (o.leaf.width+1) = some o.leaf.code ∧
  window c o.leaf.ptr 8 = some o.leaf.record ∧
  size = o.leaf.width+1 ∧ o.leaf.ptr % 4 = 0 ∧ o.leaf.off+4 ≤ 8 ∧
  c.entry+21 ≤ 0x402000 ∧ o.plt+6 ≤ 0x402000 ∧ symbol+size ≤ 4096

def check (c d : Image) (got symbol size : Nat) : Option Observation := do
  let o ← extract c d symbol
  if Shape c d got symbol size o then some o else none

theorem check_iff (c d : Image) (got symbol size : Nat) (o : Observation) :
    check c d got symbol size = some o ↔ Shape c d got symbol size o := by
  constructor
  · intro h
    obtain ⟨x,_,test⟩ := Option.bind_eq_some.mp h
    split at test
    · cases test
      assumption
    · contradiction
  · intro ok
    have unique : extract c d symbol = some o := by
      obtain ⟨a,b,_,eq,m,v,_,_,_,_,code,data,_⟩ := ok
      subst symbol
      simp [extract,a,b,m,v,code,data]
    simp only [check,unique,bind,Option.bind,if_pos ok]

theorem model {c d : Image} {slot symbol size : Nat} {o : Observation}
    (h : Shape c d slot symbol size o) :
    checkRead o.leaf.code o.leaf.record o.leaf.off o.leaf.value = true := by
  obtain ⟨_,_,_,_,mov,v,ret,_,_,_,code,data,_,_,fit,_⟩ := h
  refine (checked _ _ _ _).mpr ⟨ElfReader.encoding mov ret code,?_⟩
  unfold ElfCall.word at v
  rw [ElfLoad.subwindow data o.leaf.off 4 fit] at v
  rw [← ElfProjection.take_load]
  exact v

structure Execution (c d : Image) (table : Words) (bias : Nat) (o : Observation) : Prop where
  plt : ∀ di ax, run (window c) (window d) table bias 2 (.live ⟨c.entry,di,ax,none⟩) =
    some (.live ⟨o.plt,o.leaf.ptr,ax,some (c.entry+12)⟩)
  entered : ∀ di ax, run (window c) (window d) table bias 3 (.live ⟨c.entry,di,ax,none⟩) =
    some (.live ⟨bias+o.leaf.target,o.leaf.ptr,ax,some (c.entry+12)⟩)
  returned : ∀ di ax, run (window c) (window d) table bias 5 (.live ⟨c.entry,di,ax,none⟩) =
    some (.live ⟨c.entry+12,o.leaf.ptr,o.leaf.value,none⟩)
  exited : ∀ di ax, run (window c) (window d) table bias 8 (.live ⟨c.entry,di,ax,none⟩) =
    some (.exited (o.leaf.value % 256))

private theorem plt_opcode {mem : Memory} {pc got : Nat} (h : indirect mem pc = some got) :
    fetch mem pc = none := by
  have ff : mem pc 1 = some [0xff] := by
    by_cases ne : mem pc 1 = some [0xff]
    · exact ne
    simp [indirect,ne,guard] at h
    cases h
  simp [fetch,ff]

theorem execute {c d : Image} {slot symbol size bias : Nat} {o : Observation}
    (h : Shape c d slot symbol size o) (addr : Bias bias) (initial : Words) :
    Execution c d (relocate initial slot bias symbol) bias o := by
  obtain ⟨lea,call,jump,eq,mov,word,ret,arg,num,sys,_,_,_,_,_,lo,hi,_⟩ := h
  have ff := plt_opcode jump
  obtain ⟨low,_,_⟩ := addr
  have h0 : c.entry < bias := by omega
  have h7 : c.entry + 7 < bias := by omega
  have h12 : c.entry + 12 < bias := by omega
  have h14 : c.entry + 14 < bias := by omega
  have h19 : c.entry + 19 < bias := by omega
  have hp : o.plt < bias := by omega
  have ht : ¬ bias + symbol < bias := by omega
  have hr : ¬ bias + (symbol + o.leaf.width) < bias := by omega
  constructor <;> intro di ax <;>
    simp [run, step, Option.orElse, ElfCall.step, transfer, guard, lea, call, jump, ff, eq,
      mov, word, ret, arg, num, sys, h0, h7, h12, h14, h19, hp, ht, hr,
      Nat.add_assoc, Nat.add_sub_cancel_left, (relocation initial slot bias symbol).1]

end AbiLean.DsoCall
