/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasEvents

/-!
# Two PIC loads in the placed instruction machine

A second fault records the value returned to the executable by the
first call. It requires a reached MOV in the right-hand image. Success
is observed at the two return PCs and at process exit. The machine here
uses absolute coordinates for both instruction and operand addresses.
-/
namespace AbiLean.AliasCPU
open GnuImage (Image)
open RelayCPU (Body run tick run_add)
open RelayFiles (Frame Caller)
open NeededMachine (Cpu result)
open DsoCall (Words)
open DataCPU (Left Placed body instr left_tick load_path)
open PageCPU (Trap)
open PageRead (First Policy)
open AliasModel (Event success)

def At (app left right : Image) (bl br : Nat) (words : Words) (cpu : Body) (π : Policy)
    (start : Cpu) : Event → Prop
  | .first pc addr i r => Trap app left bl words cpu π start pc addr i r
  | .second x pc addr i r =>
    (∃ reg, run app words cpu 7 start = some (.live reg) ∧ reg.pc = app.entry+12 ∧ reg.ax = x) ∧
    Trap app right br words cpu π start pc addr i r
  | .returned x y s =>
    (∃ a b, run app words cpu 7 start = some (.live a) ∧ a.pc = app.entry+12 ∧ a.ax = x ∧
      run app words cpu 15 start = some (.live b) ∧ b.pc = app.entry+27 ∧ b.ax = y ∧ b.r12 = x) ∧
    run app words cpu 20 start = some (.exited s)
  | _ => False

def start (app : Image) (di ax r12 : Nat) := Cpu.live ⟨app.entry,di,ax,r12,none⟩

variable {app left right : Image} {f : Frame} {bl br pcA pcB sizeA sizeB got g2 : Nat}
  {slot peer ptr ref x y k : Nat} {words data : Words} {cpu : Body} {π : Policy}
  {init : Cpu} {e t : Event} {why : PageRead.Denial}

private theorem disjoint {pc addr i r pc' addr' i' r'}
    (placed : Placed bl br) (a : Trap app left bl words cpu π init pc addr i r)
    (b : Trap app right br words cpu π init pc' addr' i' r') : False := by
  have eq := (a.unique b).1
  obtain ⟨_,_,_,_,_,⟨lo,hi,_⟩,_,rfl,_⟩ := a
  obtain ⟨_,_,_,_,_,⟨lo',hi',_⟩,_,rfl,_⟩ := b
  have := placed.2.2
  omega

theorem At.unique (placed : Placed bl br) (a : At app left right bl br words cpu π init e)
    (b : At app left right bl br words cpu π init t) : e = t := by
  cases e <;> cases t <;> simp only [At] at a b <;> try contradiction
  · obtain ⟨rfl,rfl,rfl,rfl⟩ := a.unique b
    rfl
  · exact (disjoint placed a b.2).elim
  · exact (a.no_exit b.2).elim
  · exact (disjoint placed b a.2).elim
  · obtain ⟨⟨ra,ha,_,rfl⟩,ta⟩ := a
    obtain ⟨⟨rb,hb,_,rfl⟩,tb⟩ := b
    cases Cpu.live.inj (Option.some.inj (ha.symm.trans hb))
    obtain ⟨rfl,rfl,rfl,rfl⟩ := ta.unique tb
    rfl
  · exact (a.2.no_exit b.2).elim
  · exact (b.no_exit a.2).elim
  · exact (b.2.no_exit a.2).elim
  · obtain ⟨⟨_,ra,_,_,_,ha,_,rfl,rfl⟩,sa⟩ := a
    obtain ⟨⟨_,rb,_,_,_,hb,_,rfl,rfl⟩,sb⟩ := b
    cases Cpu.live.inj (Option.some.inj (ha.symm.trans hb))
    cases Cpu.exited.inj (Option.some.inj (sa.symm.trans sb))
    rfl

theorem At.finite (a : At app left right bl br words cpu π init e) :
    ¬ ∀ n, ∃ reg, run app words cpu n init = some (.live reg) := by
  cases e with
  | first => exact PageCPU.Trap.finite a
  | second => exact PageCPU.Trap.finite a.2
  | returned =>
    intro inf
    obtain ⟨_,alive⟩ := inf 20
    cases Option.some.inj (a.2.symm.trans alive)
  | _ => exact False.elim a

private theorem swap (placed : Placed bl br) : Placed br bl :=
  ⟨placed.2.1,placed.1,placed.2.2.symm⟩

private theorem commute (placed : Placed bl br) :
    body left right bl br words data = body right left br bl words data := by
  funext r
  have := placed.2.2
  unfold body
  split <;> split <;> first | rfl | omega

theorem entry (caller : Caller app f) (a : Left left pcA sizeA got) (placed : Placed bl br)
    (ga : words f.left.got = some (bl+pcA)) (gb : words f.right.got = some (br+pcB))
    (g : words (bl+got) = some slot) (p : words slot = some ptr) (v : data ptr = some x)
    (di ax r12 : Nat) :
    let go := run app words (body left right bl br words data)
    go 7 (start app di ax r12) = some (.live ⟨app.entry+12,f.ptr,x,r12,none⟩) ∧
    go 11 (start app di ax r12) = some (.live ⟨br+pcB,f.ptr,x,x,some (app.entry+27)⟩) := by
  have enter := RelayCPU.enters_first (body := body left right bl br words data) caller ga di ax r12
  have ret := (run_add enter 4).trans
    (load_path (app := app) (right := right) a placed g p v f.ptr ax r12 (app.entry+12)).2.2.2
  exact ⟨ret,(run_add ret 4).trans (RelayCPU.enters_second caller gb x r12)⟩

theorem returned (caller : Caller app f) (a : Left left pcA sizeA got)
    (b : Left right pcB sizeB g2) (placed : Placed bl br)
    (ga : words f.left.got = some (bl+pcA)) (gb : words f.right.got = some (br+pcB))
    (g : words (bl+got) = some slot) (h : words (br+g2) = some peer)
    (p : words slot = some ptr) (q : words peer = some ref)
    (v : data ptr = some x) (w : data ref = some y) (di ax r12 : Nat) :
    At app left right bl br words (body left right bl br words data) π
      (start app di ax r12) (success x y) := by
  obtain ⟨first,second⟩ := entry (right := right) caller a placed ga gb g p v di ax r12
  have path := (load_path (app := app) (right := left) b (swap placed)
    h q w f.ptr x x (app.entry+27)).2.2.2
  rw [commute (swap placed)] at path
  have ret := (run_add second 4).trans path
  exact ⟨⟨_,_,first,rfl,rfl,ret,rfl,rfl,rfl⟩,(run_add ret 5).trans (RelayCPU.exits caller x y)⟩

theorem second (caller : Caller app f) (a : Left left pcA sizeA got)
    (b : Left right pcB sizeB g2) (placed : Placed bl br)
    (ga : words f.left.got = some (bl+pcA)) (gb : words f.right.got = some (br+pcB))
    (g : words (bl+got) = some slot) (h : words (br+g2) = some peer)
    (p : words slot = some ptr) (q : words peer = some ref)
    (v : data ptr = some x) (fail : data ref = none) (denied : First π ref 4 k why)
    (di ax r12 : Nat) :
    At app left right bl br words (body left right bl br words data) π
      (start app di ax r12) (.second x (br+(pcB+10)) (ref+k) k why) := by
  obtain ⟨first,enter⟩ := entry (right := right) caller a placed ga gb g p v di ax r12
  refine ⟨⟨_,first,rfl,rfl⟩,?_⟩
  rw [commute placed] at enter ⊢
  obtain ⟨size,limit,_,op,mode,rel,o1,m1,mov,reg,_⟩ := b
  have abs := RelayFiles.placed_relative br rel
  let go := run app words (body right left br bl words data)
  have gotB : go 12 (start app di ax r12) =
      some (.live ⟨br+(pcB+7),f.ptr,peer,x,some (app.entry+27)⟩) := by
    rw [show 12 = 11+1 by rfl]
    unfold go
    rw [run,enter,Option.some_bind,left_tick (swap placed) _ _ _ _ _ (by omega)]
    simp only [instr,op,mode,bind,Option.bind,pure,Nat.add_assoc,abs,h,Option.map]
  have stop : go 13 (start app di ax r12) =
      some (.live ⟨br+(pcB+10),f.ptr,ref,x,some (app.entry+27)⟩) := by
    unfold go at *
    rw [run,gotB,Option.some_bind,left_tick (swap placed) _ _ _ _ _ (by omega)]
    simp only [instr,o1,m1,bind,Option.bind,pure,Nat.add_assoc,Nat.reduceAdd,q,Option.map]
  refine ⟨13,_,.operand,stop,?_,?_,denied,rfl,rfl⟩
  · rw [left_tick (swap placed) _ _ _ _ _ (by omega)]
    simp only [instr,mov,reg,bind,Option.bind,pure,fail,Option.map]
  · refine ⟨by dsimp; omega,by dsimp; omega,?_⟩
    simp only [Nat.add_sub_cancel_left]
    exact ⟨mov,reg⟩

end AbiLean.AliasCPU
