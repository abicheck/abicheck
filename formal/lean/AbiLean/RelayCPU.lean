/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayCode

/-!
# Stepping the caller at absolute addresses

The instruction pointer dispatches to an application instruction or
an instruction in a mapped DSO. The loaded GOT holds absolute addresses.
The counters below count individual instructions, including both jumps
of each forwarding function.
-/
namespace AbiLean.RelayCPU
open GnuImage (Image read)
open DsoCall (Words)
open NeededMachine (Regs Cpu caller result)
open RelayFiles (Frame Caller)

abbrev Body := Regs → Option Regs

def tick (app : Image) (words : Words) (body : Body) : Cpu → Option Cpu
  | .exited _ => none
  | .live s =>
    if s.pc < 0x402000 then
      NeededMachine.step (read app) (fun _ _ => none) (fun _ _ => none) 0 0 words (.live s)
    else (body s).map Cpu.live

def run (app : Image) (words : Words) (body : Body) : Nat → Cpu → Option Cpu
  | 0, s => some s
  | n+1, s => (run app words body n s).bind (tick app words body)

variable {app : Image} {words : Words} {body : Body} {n : Nat} {s v : Cpu}
  {f : Frame} {a b : Nat}

theorem run_add (before : run app words body n s = some v) (k : Nat) :
    run app words body (n+k) s = run app words body k v := by
  induction k with
  | zero => exact before
  | succ k ih => rw [Nat.add_succ,run,ih]; rfl

/-- A finite prefix after which every step preserves the outstanding
continuation and saved result. The PC remains in provider code. -/
def Forever (app : Image) (words : Words) (body : Body) (s : Cpu)
    (ptr r12 saved : Nat) : Prop :=
  ∃ first, ∀ n, ∃ r, run app words body (first+n) s = some (.live r) ∧
    0x402000 ≤ r.pc ∧ r.pc < 2^47 ∧ r.di = ptr ∧ r.r12 = r12 ∧ r.saved = some saved

theorem Forever.prepend {ptr r12 saved}
    (loop : Forever app words body v ptr r12 saved) (pre : run app words body n s = some v) :
    Forever app words body s ptr r12 saved := by
  obtain ⟨k,h⟩ := loop
  refine ⟨n+k,fun j => ?_⟩
  rw [Nat.add_assoc,run_add pre]
  exact h j

/-- No earlier error, stuck state or exit can precede an infinite suffix. -/
theorem Forever.live {ptr r12 saved}
    (loop : Forever app words body s ptr r12 saved) (k : Nat) :
    ∃ r, run app words body k s = some (.live r) := by
  obtain ⟨first,h⟩ := loop
  obtain ⟨_,hit,_⟩ := h (k+1)
  rw [show first + (k + 1) = k + 1 + first by omega] at hit
  have stuck : run app words body (k+1) s ≠ none := by
    intro dead
    have all (t : Nat) : run app words body (k+1+t) s = none := by
      induction t with
      | zero => exact dead
      | succ t ih => rw [Nat.add_succ,run,ih]; rfl
    rw [all] at hit
    cases hit
  rw [run] at stuck
  cases eq : run app words body k s with
  | none => exact (stuck (by rw [eq]; rfl)).elim
  | some state =>
    cases state with
    | exited _ => exact (stuck (by rw [eq]; rfl)).elim
    | live r => exact ⟨r,rfl⟩

theorem enters_first (code : Caller app f) (got : words f.left.got = some a)
    (di ax r12 : Nat) :
    run app words body 3 (.live ⟨app.entry,di,ax,r12,none⟩) =
      some (.live ⟨a,f.ptr,ax,r12,some (app.entry+12)⟩) := by
  obtain ⟨⟨lea,call,jump,_,_,hi,_⟩,_,_,_,_,_,_,_,_,_,stop,_⟩ := code
  have pc : app.entry < 0x402000 := by omega
  have plus : app.entry+7 < 0x402000 := by omega
  have plt : f.pltA < 0x402000 := by omega
  simp [run,tick,NeededMachine.step,NeededMachine.code,pc,plus,plt,lea,call,jump,got,guard,
    Nat.add_assoc]

theorem enters_second (code : Caller app f) (got : words f.right.got = some b) (x r12 : Nat) :
    run app words body 4 (.live ⟨app.entry+12,f.ptr,x,r12,none⟩) =
      some (.live ⟨b,f.ptr,x,x,some (app.entry+27)⟩) := by
  obtain ⟨_,⟨lea,call,jump,_,_,hi,_⟩,save,_,_,_,_,_,_,_,stop,_⟩ := code
  have savePc : app.entry+12 < 0x402000 := by omega
  have leaPc : app.entry+15 < 0x402000 := by omega
  have callPc : app.entry+22 < 0x402000 := by omega
  have plt : f.pltB < 0x402000 := by omega
  simp only [Nat.add_assoc] at call
  simp [run,tick,NeededMachine.step,NeededMachine.code,savePc,leaPc,callPc,plt,save,lea,
    call,jump,got,guard,Nat.add_assoc]

theorem exits (code : Caller app f) (x y : Nat) :
    run app words body 5 (.live ⟨app.entry+27,f.ptr,y,x,none⟩) =
      some (.exited (result x y % 256)) := by
  obtain ⟨_,_,_,shift,add,arg,num,sys,_,_,stop,_⟩ := code
  have p : app.entry+27 < 0x402000 := by omega
  have q : app.entry+31 < 0x402000 := by omega
  have r : app.entry+34 < 0x402000 := by omega
  have s : app.entry+36 < 0x402000 := by omega
  have t : app.entry+41 < 0x402000 := by omega
  simp [run,tick,NeededMachine.step,NeededMachine.code,p,q,r,s,t,shift,add,arg,num,sys,
    result,guard,Nat.add_assoc]

def Execution (app : Image) (words : Words) (body : Body) (ptr : Nat)
    (out : RelayCalls.Result) : Prop :=
  ∀ di ax r12,
    let start := Cpu.live ⟨app.entry,di,ax,r12,none⟩
    match out with
    | .cycleFirst => Forever app words body start ptr r12 (app.entry+12)
    | .cycleSecond x =>
      (∃ n, run app words body n start = some (.live ⟨app.entry+12,ptr,x,r12,none⟩)) ∧
      Forever app words body start ptr x (app.entry+27)
    | .returned x y =>
      ∃ n k, run app words body n start = some (.live ⟨app.entry+12,ptr,x,r12,none⟩) ∧
        run app words body (n+k) start = some (.live ⟨app.entry+27,ptr,y,x,none⟩) ∧
        run app words body (n+k+5) start = some (.exited (result x y % 256))

end AbiLean.RelayCPU
