/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataCPU
import AbiLean.PageRead

/-!
# First fault at an absolute MOV instruction

An undefined step on its own is not a fault observation. A fault must
have a reached instruction of the appropriate width, a denied byte
at the address held in RAX, and no successful next step.
-/
namespace AbiLean.PageCPU
open GnuImage (Image)
open RelayCPU (Body tick run run_add)
open RelayFiles (Frame Caller)
open NeededMachine (Cpu Regs result)
open DsoCall (Words)
open DataCPU (Left Placed body instr left_tick)
open PageRead (Denial First Policy)

inductive Site where
  | slot
  | operand
  deriving DecidableEq, Repr

def Site.width : Site → Nat | .slot => 8 | .operand => 4

def Site.offset : Site → Nat | .slot => 7 | .operand => 10

def Operand (left : Image) (base pc : Nat) (site : Site) : Prop :=
  base ≤ pc ∧ pc < base+4096 ∧
  match site with
  | .slot => GnuImage.read left (pc-base) 1 = some [0x48] ∧
      GnuImage.read left (pc-base+1) 2 = some [0x8b,0]
  | .operand => GnuImage.read left (pc-base) 1 = some [0x8b] ∧
      GnuImage.read left (pc-base+1) 1 = some [0]

inductive Outcome where
  | fault (pc address index : Nat) (reason : Denial)
  | returned (x y status : Nat)
  deriving DecidableEq, Repr

def Trap (app left : Image) (bl : Nat) (words : Words) (cpu : Body) (policy : Policy)
    (start : Cpu) (pc addr k : Nat) (why : Denial) : Prop :=
  ∃ n r site, run app words cpu n start = some (.live r) ∧
    tick app words cpu (.live r) = none ∧ Operand left bl r.pc site ∧
    First policy r.ax site.width k why ∧ pc = r.pc ∧ addr = r.ax+k

def Observed (app left : Image) (bl : Nat) (words : Words) (cpu : Body) (policy : Policy) :
    Outcome → Prop
  | .returned x y status => DataCPU.Observation app words cpu x y status
  | .fault pc addr k why =>
    ∃ di ax r12, Trap app left bl words cpu policy (.live ⟨app.entry,di,ax,r12,none⟩) pc addr k why

def Blocked (app left : Image) (bl : Nat) (words : Words) (cpu : Body) (policy : Policy)
    (pc addr k : Nat) (why : Denial) : Prop :=
  ∀ di ax r12, Trap app left bl words cpu policy (.live ⟨app.entry,di,ax,r12,none⟩) pc addr k why

variable {app left right : Image} {bl br pcA sizeA got slot ptr x y : Nat} {f : Frame}
  {words data : Words} {cpu : Body} {start : Cpu} {policy : Policy} {k n m : Nat}
  {pc addr pc' addr' l : Nat} {why why' : Denial} {o : Outcome}

private theorem last {s t : Cpu} (atS : run app words cpu n start = some s)
    (stop : tick app words cpu s = none) (atT : run app words cpu m start = some t) :
    m ≤ n := by
  apply Nat.le_of_not_lt
  intro lt
  have dead (j : Nat) : run app words cpu (n+1+j) start = none := by
    induction j with
    | zero => rw [Nat.add_zero,run,atS,Option.some_bind,stop]
    | succ j ih => rw [Nat.add_succ,run,ih]; rfl
  rw [show m = n+1+(m-(n+1)) by omega,dead] at atT
  contradiction

theorem Trap.unique (a : Trap app left bl words cpu policy start pc addr k why)
    {image : Image} {bias : Nat}
    (b : Trap app image bias words cpu policy start pc' addr' l why') :
    pc = pc' ∧ addr = addr' ∧ k = l ∧ why = why' := by
  obtain ⟨n,r,_,seen,stop,_,⟨_,before,hit⟩,rfl,rfl⟩ := a
  obtain ⟨m,s,_,other,halt,_,⟨_,earlier,miss⟩,rfl,rfl⟩ := b
  cases Nat.le_antisymm (last seen stop other) (last other halt seen)
  cases Cpu.live.inj (Option.some.inj (seen.symm.trans other))
  have le : k ≤ l := Nat.le_of_not_lt fun lt => by
    have := before l lt
    rw [miss] at this
    contradiction
  have ge : l ≤ k := Nat.le_of_not_lt fun lt => by
    have := earlier k lt
    rw [hit] at this
    contradiction
  cases Nat.le_antisymm le ge
  exact ⟨rfl,rfl,rfl,Option.some.inj (hit.symm.trans miss)⟩

theorem Trap.finite (a : Trap app left bl words cpu policy start pc addr k why) :
    ¬ ∀ j, ∃ r, run app words cpu j start = some (.live r) := by
  obtain ⟨n,_,_,seen,stop,_⟩ := a
  intro infinite
  obtain ⟨_,alive⟩ := infinite (n+1)
  have := last seen stop alive
  omega

theorem Trap.no_exit (a : Trap app left bl words cpu policy start pc addr k why)
    {status : Nat} (done : run app words cpu m start = some (.exited status)) : False := by
  obtain ⟨n,r,_,seen,stop,_⟩ := a
  cases Nat.le_antisymm (last seen stop done) (last done rfl seen)
  cases Option.some.inj (seen.symm.trans done)

theorem Blocked.iff (a : Blocked app left bl words cpu policy pc addr k why) :
    Observed app left bl words cpu policy o ↔ o = .fault pc addr k why := by
  cases o with
  | returned x y code =>
    constructor
    · rintro ⟨di,ax,r12,r,_,_,_,done⟩
      exact False.elim ((a di ax r12).no_exit done)
    · intro impossible; contradiction
  | fault p q _ reason =>
    constructor
    · rintro ⟨di,ax,r12,hit⟩
      obtain ⟨rfl,rfl,rfl,rfl⟩ := Trap.unique hit (a di ax r12)
      rfl
    · intro eq
      cases eq
      exact ⟨0,0,0,a 0 0 0⟩

theorem returned_iff (ok : DataCPU.Execution app f cpu words x y) :
    Observed app left bl words cpu policy o ↔ o = .returned x y (result x y % 256) := by
  cases o with
  | returned v w status =>
    simp only [Observed,Outcome.returned.injEq,ok.observation_iff]
  | fault p q _ reason =>
    constructor
    · rintro ⟨di,ax,r12,hit⟩
      exact False.elim (Trap.no_exit hit (ok di ax r12).2.2)
    · intro impossible; contradiction

private theorem got_load (code : Caller app f) (first : Left left pcA sizeA got)
    (placed : Placed bl br) (a : words f.left.got = some (bl+pcA))
    (g : words (bl+got) = some slot) (di ax r12 : Nat) :
    run app words (body left right bl br words data) 4 (.live ⟨app.entry,di,ax,r12,none⟩) =
      some (.live ⟨bl+(pcA+7),f.ptr,slot,r12,some (app.entry+12)⟩) := by
  obtain ⟨size,limit,_,op,mode,rel,_⟩ := first
  have abs := RelayFiles.placed_relative bl rel
  rw [run,RelayCPU.enters_first code a,Option.some_bind,left_tick placed _ _ _ _ _ (by omega)]
  simp only [instr,op,mode,bind,Option.bind,pure,Nat.add_assoc,abs,g,Option.map]

theorem slot_blocked (code : Caller app f) (first : Left left pcA sizeA got)
    (placed : Placed bl br) (a : words f.left.got = some (bl+pcA))
    (g : words (bl+got) = some slot) (fail : words slot = none)
    (denied : First policy slot 8 k why) :
    Blocked app left bl words (body left right bl br words data) policy
      (bl+(pcA+7)) (slot+k) k why := by
  intro di ax r12
  have reach := got_load (right := right) (data := data) code first placed a g di ax r12
  obtain ⟨size,limit,_,_,_,_,op,mode,_⟩ := first
  refine ⟨4,_,.slot,reach,?_,?_,denied,rfl,rfl⟩
  · rw [left_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,op,mode,bind,Option.bind,pure,fail,Option.map]
  · refine ⟨by dsimp; omega,by dsimp; omega,?_⟩
    simp only [Nat.add_sub_cancel_left]
    exact ⟨op,mode⟩

theorem operand_blocked (code : Caller app f) (first : Left left pcA sizeA got)
    (placed : Placed bl br) (a : words f.left.got = some (bl+pcA))
    (g : words (bl+got) = some slot) (p : words slot = some ptr) (fail : data ptr = none)
    (denied : First policy ptr 4 k why) :
    Blocked app left bl words (body left right bl br words data) policy
      (bl+(pcA+10)) (ptr+k) k why := by
  intro di ax r12
  have reach := got_load (right := right) (data := data) code first placed a g di ax r12
  obtain ⟨size,limit,_,_,_,_,op,mode,mov,reg,_⟩ := first
  have atRead : run app words (body left right bl br words data) 5
      (.live ⟨app.entry,di,ax,r12,none⟩) =
      some (.live ⟨bl+(pcA+10),f.ptr,ptr,r12,some (app.entry+12)⟩) := by
    rw [run,reach,Option.some_bind,left_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,op,mode,bind,Option.bind,pure,Nat.add_assoc,Nat.reduceAdd,p,Option.map]
  refine ⟨5,_,.operand,atRead,?_,?_,denied,rfl,rfl⟩
  · rw [left_tick placed _ _ _ _ _ (by omega)]
    simp only [instr,mov,reg,bind,Option.bind,pure,fail,Option.map]
  · refine ⟨by dsimp; omega,by dsimp; omega,?_⟩
    simp only [Nat.add_sub_cancel_left]
    exact ⟨mov,reg⟩

end AbiLean.PageCPU
