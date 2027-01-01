/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelaySemantics
import AbiLean.RelayPhysical

/-!
# Two placed instructions for one provider edge

The instruction step dispatches by virtual PC, without an expected
provider, successor, load displacement or return value. Direct and
indirect jumps use signed displacements from the absolute instruction
end. Indirect jumps consult relocated words, and MOV reads the immutable
caller mapping. The single saved return address models the stack slot.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw Image read executable)
open NeededBinding (Biases Target address)
open NeededMachine (Regs reader relative)
open DsoCall (Words)
open RelayAddress (emit)
open RelayLink (Schedule ScheduleOK link store)
open RelayPatch (Write)
open RelayWalk (Edge)

/-- The operand bytes of a placed instruction use absolute addresses. -/
def placedMemory (img : Image) (base : Nat) : ElfCall.Memory :=
  fun addr n => if base ≤ addr then read img (addr-base) n else none

/-- One instruction in an already selected DSO. MOV and RET use the
restricted byte decoder shared with the two-site caller. -/
def dsoLocal (app img : Image) (base : Nat) (words : Words) (r : Regs) : Option Regs := do
  let pc := r.pc - base
  match reader (read img) pc with
  | some (.mov off width) =>
    guard (executable img pc width = true)
    let value ← ElfCall.word (read app) (r.di+off)
    return { r with pc := r.pc+width, ax := value }
  | some .ret =>
    guard (executable img pc 1 = true)
    let ret ← r.saved
    return { r with pc := ret, saved := none }
  | _ =>
    match ← read img pc 1 with
    | [0xe9] =>
      guard (executable img pc 5 = true)
      let dest ← relative (placedMemory img base) (r.pc+1)
      return { r with pc := dest }
    | [0xff] =>
      guard (executable img pc 6 = true)
      guard (read img (pc+1) 1 = some [0x25])
      let slot ← relative (placedMemory img base) (r.pc+2)
      let dest ← words slot
      return { r with pc := dest }
    | _ => none

def dsoStep (i : Input) (bias : Biases) (words : Words) (r : Regs) : Option Regs := do
  let x ← i.world.names.find? (fun x => decide (bias x ≤ r.pc ∧ r.pc < bias x + 4096))
  let d ← i.find x
  dsoLocal i.app d.img (bias x) words r

def afterTransfer (bias : Biases) (ptr ax r12 saved : Nat) : Edge Target Nat → Regs
  | .next u => ⟨address bias u,ptr,ax,r12,some saved⟩
  | .stop x => ⟨saved,ptr,x,r12,none⟩

variable {img : Image} {field dest : Nat} {i : Input} {bias : Biases} {x : DsoLoad.Bytes}
  {raw : Raw} {fs : List File} {s : Schedule} {ps : List Write} {d : Object}
  {ptr : Nat} {t : Target} {e : Edge Target Nat}

/-- A relative operand keeps its signed meaning when placed. In the
negative-displacement case the link-time target must already exist. -/
theorem placed_relative (base : Nat) (jump : relative (read img) field = some dest) :
    relative (placedMemory img base) (base+field) = some (base+dest) := by
  have same : ElfCall.word (placedMemory img base) (base+field) =
      ElfCall.word (read img) field := by
    simp [ElfCall.word,placedMemory,Nat.add_sub_cancel_left]
  obtain ⟨n,val,step⟩ := Option.bind_eq_some.mp jump
  rw [relative,same,val]
  simp only [bind,Option.bind,pure] at step ⊢
  split at step <;> rename_i sign
  · rw [if_pos sign]
    cases step
    simp [Nat.add_assoc]
  · rw [if_neg sign]
    by_cases bound : 2^32 ≤ field+4+n
    · simp only [guard,if_pos bound,pure,Option.bind,Option.some.injEq] at step
      simp only [guard,if_pos (show 2^32 ≤ base+field+4+n by omega),
        pure,Option.bind,Option.some.injEq]
      omega
    · simp only [guard,if_neg bound,failure,Option.bind] at step
      contradiction

theorem dso_at (placed : RelayAddress.Admissible i.world.names bias)
    (owner : x ∈ i.world.names) (find : i.find x = some d) (words : Words) (r : Regs)
    (low : bias x ≤ r.pc) (high : r.pc < bias x + 4096) :
    dsoStep i bias words r = dsoLocal i.app d.img (bias x) words r := by
  have dispatch : i.world.names.find? (fun y =>
      decide (bias y ≤ r.pc ∧ r.pc < bias y + 4096)) = some x := by
    cases found : i.world.names.find? (fun y =>
        decide (bias y ≤ r.pc ∧ r.pc < bias y + 4096)) with
    | none =>
      exact (List.find?_eq_none.mp found x owner (decide_eq_true ⟨low,high⟩)).elim
    | some y =>
      have mem := List.mem_of_find?_eq_some found
      have hit := List.find?_some found
      simp only [decide_eq_true_eq] at hit
      by_cases same : x = y
      · rw [same]
      · have apart := placed.2 x owner y mem same
        omega
  simp only [dsoStep,dispatch,bind,Option.bind,find]

private theorem executable_part {pc size k n : Nat}
    (valid : GnuImage.Profile raw false img)
    (all : executable img pc size = true) (pos : 0 < n) (fit : k + n ≤ size) :
    executable img (pc+k) n = true := by
  obtain ⟨seg,mem,⟨lo,_,hi,inFile⟩,mode⟩ := (GnuImage.executable_iff valid _ _).mp all
  exact (GnuImage.executable_iff valid _ _).mpr
    ⟨seg,mem,⟨by omega,by omega,by omega,inFile⟩,mode⟩

private theorem jump_bytes {pc slot : Nat}
    (jump : NeededMachine.caller (read img) pc = some (.jump slot)) :
    read img pc 1 = some [0xff] ∧ read img (pc+1) 1 = some [0x25] ∧
      relative (read img) (pc+2) = some slot := by
  obtain ⟨op,opcode,body⟩ := Option.bind_eq_some.mp jump
  split at body <;> simp [bind,Option.bind_eq_some,pure,guard] at body
  · exact ⟨opcode,body⟩
  · split at body <;> simp [Option.bind_eq_some] at body

private theorem direct_step {app : Image} {base pc plt : Nat}
    (words : Words) (ptr ax r12 saved : Nat)
    (rx : executable img pc 5 = true)
    (opcode : read img pc 1 = some [0xe9])
    (rel : relative (read img) (pc+1) = some plt) :
    dsoLocal app img base words ⟨base+pc,ptr,ax,r12,some saved⟩ =
      some ⟨base+plt,ptr,ax,r12,some saved⟩ := by
  have other : reader (read img) pc = none := by simp [reader,ElfCall.fetch,opcode]
  have dest := placed_relative base rel
  simp only [dsoLocal,Nat.add_sub_cancel_left,other,opcode,guard,if_pos rx,
    bind,Option.bind,pure,Nat.add_assoc,dest]

private theorem indirect_step {app : Image} {base plt slot target : Nat}
    (words : Words) (ptr ax r12 saved : Nat)
    (rx : executable img plt 6 = true)
    (jump : NeededMachine.caller (read img) plt = some (.jump slot))
    (hit : words (base+slot) = some target) :
    dsoLocal app img base words ⟨base+plt,ptr,ax,r12,some saved⟩ =
      some ⟨target,ptr,ax,r12,some saved⟩ := by
  obtain ⟨opcode,modrm,rel⟩ := jump_bytes jump
  have other : reader (read img) plt = none := by simp [reader,ElfCall.fetch,opcode]
  have dest := placed_relative base rel
  simp only [dsoLocal,Nat.add_sub_cancel_left,other,opcode,guard,if_pos rx,modrm,if_true,
    bind,Option.bind,pure,Nat.add_assoc,dest,hit]

private theorem leaf_steps {app : Image} {base pc size off width value : Nat}
    (words : Words) (ptr ax r12 saved : Nat)
    (valid : GnuImage.Profile raw false img)
    (rx : executable img pc size = true)
    (body : NeededMachine.Leaf (read app) (read img) ptr pc size off width value) :
    dsoLocal app img base words ⟨base+pc,ptr,ax,r12,some saved⟩ =
      some ⟨base+(pc+width),ptr,value,r12,some saved⟩ ∧
    dsoLocal app img base words ⟨base+(pc+width),ptr,value,r12,some saved⟩ =
      some ⟨saved,ptr,value,r12,none⟩ := by
  obtain ⟨mov,ret,load,sizeEq,_⟩ := body
  have pos : 0 < width := by
    by_cases h : width = 0
    · rw [h,Nat.add_zero,mov] at ret
      cases ret
    · omega
  have ins := executable_part valid rx (k := 0) pos (by omega)
  have last := executable_part valid rx (k := width) (n := 1) (by decide) (by omega)
  simp only [Nat.add_zero] at ins
  simp only [dsoLocal,Nat.add_sub_cancel_left,mov,ret,load,guard,if_pos ins,if_pos last,
    bind,Option.bind,pure,Nat.add_assoc,and_self]

/-- One abstract transfer is exactly two individual instruction steps.
The intermediate PC stays in the current DSO, and both paths retain the
argument register, R12 and the saved continuation through the first step. -/
theorem transfer_pair (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps)
    (placed : RelayAddress.Admissible i.world.names bias) (w : Words)
    (mapped : MappedTarget fs i t) (edge : Transfer i ptr (store ps) t e)
    (ax r12 saved : Nat) :
    ∃ mid, dsoStep i bias (emit bias w ps) ⟨address bias t,ptr,ax,r12,some saved⟩ = some mid ∧
      dsoStep i bias (emit bias w ps) mid = some (afterTransfer bias ptr ax r12 saved e) ∧
      0x402000 ≤ mid.pc ∧ mid.pc < 2^47 ∧ mid.di = ptr ∧ mid.r12 = r12 ∧
      mid.saved = some saved := by
  obtain ⟨owner,pos,bound,d,f,find,_,valid,_,_,rx⟩ := mapped
  obtain ⟨lo,_,hi⟩ := placed.1 _ owner
  have at_pc (pc di a : Nat) (inPage : pc < 4096) :
      dsoStep i bias (emit bias w ps) ⟨bias t.owner + pc,di,a,r12,some saved⟩ =
      dsoLocal i.app d.img (bias t.owner) (emit bias w ps)
        ⟨bias t.owner + pc,di,a,r12,some saved⟩ :=
    dso_at placed owner find _ _ (by simp) (by simp [inPage])
  unfold address
  rw [at_pc _ _ _ (by omega)]
  cases edge with
  | @stop obj off width value first _ body =>
    have hit : i.find t.owner = some obj := (DsoScope.pick_some _ _ _).mpr first
    cases Option.some.inj (find.symm.trans hit)
    obtain ⟨mov,ret⟩ := leaf_steps (base := bias t.owner) (emit bias w ps) ptr ax r12 saved
      valid.1 rx body
    have size := body.2.2.2.1
    refine ⟨_,mov,?_,?_,?_,rfl,rfl,rfl⟩
    · rw [at_pc _ _ _ (by omega)]
      exact ret
    · simp only
      omega
    · simp only
      omega
  | @next obj q r plt u first _ body slot =>
    have hit : i.find t.owner = some obj := (DsoScope.pick_some _ _ _).mpr first
    cases Option.some.inj (find.symm.trans hit)
    obtain ⟨size,opcode,rel,jump,_,pltRX,fit⟩ := body
    rw [size] at rx
    have branch := direct_step (app := i.app) (base := bias t.owner)
      (emit bias w ps) ptr ax r12 saved rx opcode rel
    have installed : emit bias w ps (bias t.owner+r.got) = some (address bias u) :=
      (physical_hit input sched ready placed w slot).2.2
    refine ⟨_,branch,?_,?_,?_,rfl,rfl,rfl⟩
    · rw [at_pc _ _ _ (by omega)]
      exact indirect_step (emit bias w ps) ptr ax r12 saved pltRX jump installed
    · simp only
      omega
    · simp only
      omega

theorem transfer_steps (input : Inputs raw fs i) (sched : ScheduleOK i.world s)
    (ready : link i.world s = .ready ps)
    (placed : RelayAddress.Admissible i.world.names bias) (w : Words)
    (mapped : MappedTarget fs i t) (edge : Transfer i ptr (store ps) t e)
    (ax r12 saved : Nat) :
    ∃ mid, dsoStep i bias (emit bias w ps) ⟨address bias t,ptr,ax,r12,some saved⟩ = some mid ∧
      dsoStep i bias (emit bias w ps) mid = some (afterTransfer bias ptr ax r12 saved e) := by
  obtain ⟨mid,first,second,_⟩ := transfer_pair input sched ready placed w mapped edge ax r12 saved
  exact ⟨mid,first,second⟩

end AbiLean.RelayFiles
