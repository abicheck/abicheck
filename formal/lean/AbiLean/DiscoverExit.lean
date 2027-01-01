/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverContract

/-!
# Verify the syscall argument as well as the process status

The caller writes a 32-bit sum to EDI before invoking syscall 60. The
parent sees only the low byte. For the strace dialect used here, retain
the full unsigned decimal argument in addition to the parent's status.
-/
namespace AbiLean.DiscoverExit
open DiscoverFormat (Context)
open DiscoverTranscript (Evidence)
open DiscoverCheck (Certified)
open OwnerModel (Report)
open AliasModel (Event)
open AliasFiles (Host)
open RelayFiles (File)
open OwnerPlacement (Bases)
open OwnerPath (Search)
open NeededMachine (result)
open DiscoverStrace (lex Token)

def argument (raw : String) : Option Nat := do
  let "" :: last :: _ := (raw.splitOn "\n").reverse | none
  let .exit n ← lex last | none
  return n

def Exact (e : Evidence) : Event → Prop
  | .returned x y _ => argument e.trace = some (result x y)
  | _ => True

instance (e : Evidence) (ev : Event) : Decidable (Exact e ev) := by
  cases ev <;> unfold Exact <;> infer_instance

def verify (c : Context) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (e : Evidence) : Option Report :=
  (DiscoverCheck.verify c h s pre b z e).filter fun r => decide (Exact e r.event)

variable {v : PhaseCheck.Policy} {c : Context} {h : Host} {s : Search}
  {pre : Option File} {b : Bases} {z : Nat} {e : Evidence} {r : Report}

theorem verify_iff (v : PhaseCheck.Policy) :
    verify c h s pre b z e = some r ↔
      Certified v c h s pre b z e r ∧ Exact e r.event := by
  simp [verify,DiscoverCheck.verify_iff v]

theorem returned {x y status : Nat} (event : r.event = .returned x y status) :
    verify c h s pre b z e = some r ↔
      DiscoverCheck.verify c h s pre b z e = some r ∧
      argument e.trace = some (result x y) := by
  simp [verify,event,Exact]

theorem example_difference : result 7 11 = 123 ∧ result 8 251 = 379 ∧
    result 7 11 % 256 = result 8 251 % 256 := by decide +kernel

open RelayCPU (run tick)
open NeededMachine (Cpu Regs)
open GnuImage (Image)

variable {app left right : Image} {f : RelayFiles.Frame} {x y status bl br : Nat}
  {cpu : RelayCPU.Body} {words : DsoCall.Words} {π : PageRead.Policy} {init : Cpu}

/-- Stop on the actual syscall instruction, one step before the earlier
proof observes process exit. Only the PC and return registers matter. -/
theorem before_exit (code : RelayFiles.Caller app f)
    (atCalls : AliasCPU.At app left right bl br words cpu π init (.returned x y status)) :
    ∃ reg, run app words cpu 19 init = some (.live reg) ∧ reg.pc = app.entry+41 ∧
      reg.ax = 60 ∧ reg.di = result x y ∧ status = reg.di % 256 := by
  obtain ⟨⟨_,⟨pc,di,ax,r12,saved⟩,_,_,_,ret,hpc,hax,h12⟩,exited⟩ := atCalls
  change pc = _ at hpc
  change ax = _ at hax
  change r12 = _ at h12
  subst pc ax r12
  obtain ⟨_,_,_,shift,add,arg,num,sys,_,_,stop,_⟩ := code
  have p : app.entry+27 < 0x402000 := by omega
  have q : app.entry+31 < 0x402000 := by omega
  have r : app.entry+34 < 0x402000 := by omega
  have s : app.entry+36 < 0x402000 := by omega
  have t : app.entry+41 < 0x402000 := by omega
  let reg : Regs := ⟨app.entry+41,result x y,60,NeededMachine.shifted x,saved⟩
  have pre : run app words cpu 19 init = some (.live reg) := by
    apply (RelayCPU.run_add ret 4).trans
    simp [run,tick,NeededMachine.step,NeededMachine.code,p,q,r,s,shift,add,arg,num,
      reg,result,guard,Nat.add_assoc]
  have last := (RelayCPU.run_add pre 1).symm.trans exited
  simp [run,tick,NeededMachine.step,NeededMachine.code,t,sys,reg,guard] at last
  exact ⟨_,pre,rfl,rfl,rfl,last.symm⟩

def Enter (app : Image) (ws : DsoCall.Words) (cpu : RelayCPU.Body)
    (e : Evidence) (status : Nat) :=
  ∃ di ax r12 reg,
    run app ws cpu 19 (AliasCPU.start app di ax r12) = some (.live reg) ∧
    reg.pc = app.entry+41 ∧ reg.ax = 60 ∧ argument e.trace = some reg.di ∧
    status = reg.di % 256

def Syscall (i : PhaseData.Inputs) (b : Bases) (t : PhaseMachine.Trace)
    (e : Evidence) (status : Nat) :=
  ∃ a k, t.reloc.stop = .ready a k ∧
    match i.extra with
    | none => Enter i.u.app
        (AliasExecution.words i.u i.d PageModel.normal b.toBases t.stores)
        (AliasExecution.cpu i.u i.d PageModel.normal b.toBases t.stores) e status
    | some g => Enter i.u.app
        (OwnerCPU.words i.u i.d g a k PageModel.normal b t.stores)
        (OwnerCPU.cpu i.u i.d g a k PageModel.normal b t.stores) e status

private theorem enter (code : RelayFiles.Caller app f) (arg : argument e.trace = some (result x y))
    {di ax r12 : Nat} (hit : AliasCPU.At app left right bl br words cpu π
      (AliasCPU.start app di ax r12) (.returned x y status)) :
    Enter app words cpu e status := by
  obtain ⟨reg,start,pc,sys,eq,exit⟩ := before_exit code hit
  exact ⟨_,_,_,reg,start,pc,sys,eq.symm ▸ arg,exit⟩

private theorem entered {i : PhaseData.Inputs} {t : PhaseMachine.Trace}
    (caller : RelayFiles.Caller i.u.app i.u.frame) (event : r.event = .returned x y status)
    (arg : argument e.trace = some (result x y)) (fin : PhaseStop.finish i b PageModel.normal r t) :
    Syscall i b t e status := by
  have ready {go : Bool → Bool → Prop} {s : LivePlan.Status}
      (ok : LiveExecution.finish go r s) : ∃ a k, s = .ready a k ∧ go a k := by
    cases s with
    | ready a k => exact ⟨_,_,rfl,ok⟩
    | _ => simp [LiveExecution.finish] at ok; rw [ok] at event; contradiction
  unfold PhaseStop.finish at fin
  cases prior : i.extra with
  | none =>
    rw [prior] at fin
    obtain ⟨a,k,stop,ev,⟨di,ax,reg,atCalls⟩,eq⟩ := ready fin
    refine ⟨a,k,stop,?_⟩
    rw [prior]
    have same : ev = .returned x y status := by
      rw [← eq] at event
      cases ev <;> exact event
    rw [same] at atCalls
    exact enter caller arg atCalls
  | some g =>
    rw [prior] at fin
    obtain ⟨a,k,stop,ev,⟨di,ax,reg,atCalls⟩,eq⟩ := ready fin
    refine ⟨a,k,stop,?_⟩
    rw [prior]
    rw [eq] at event
    change ev = _ at event
    rw [event] at atCalls
    exact enter caller arg atCalls

/-- The argument from the final strace line agrees with the actual DI
register reached in the execution using the same startup writes. -/
theorem executed (ok : verify c h s pre b z e = some r) (event : r.event = .returned x y status)
    (v : PhaseCheck.Policy) :
    ∃ i o t, PhaseFiles.Selected h s pre b z (some i) ∧ SealLoop.Run o (v i) i b z t ∧
      PhaseStop.finish i b PageModel.normal r t ∧ Syscall i b t e status := by
  obtain ⟨cert,arg⟩ := (returned event).mp ok
  obtain ⟨_,_,_,_,_,_,_,_,⟨_,⟨inp,sel,_,_,_,calls⟩,_⟩,_⟩ :=
    (DiscoverCheck.verify_iff v).mp cert
  cases inp with
  | none =>
    simp [SealRun.WithCalls] at calls
    rw [calls] at event
    contradiction
  | some i =>
    obtain ⟨o,t,steps,_,fin⟩ := calls
    have code : RelayFiles.Caller i.u.app i.u.frame := by
      cases sel with
      | single p | dual p => exact p.2.2.1.2
    exact ⟨i,o,t,sel,steps,fin,entered code event arg fin⟩

end AbiLean.DiscoverExit
