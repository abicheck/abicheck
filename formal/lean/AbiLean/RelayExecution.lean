/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayAgreement
import AbiLean.RelayCPU
import AbiLean.RelayInstructions

/-!
# From the ELF catalog to instruction runs at relocated addresses

Each edge refines to two physical instructions. A terminal edge restores
the outstanding continuation. Infinite transfer sequences induce runs
that keep stepping forever at actual addresses in the loaded images.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw)
open NeededBinding (Target Biases address)
open NeededMachine (Cpu Regs)
open RelayPatch (Write)
open RelayLink (link store)
open RelayAddress (emit)
open RelayWalk (Edge Terminates Infinite)
open RelayCalls (Result Observed)
open RelayCPU (run run_add Forever Execution tick)

def relocated (i : Input) (ps : List Write) (bias : Biases) :=
  emit bias (initialWords i bias) ps

abbrev machine (i : Input) (ps : List Write) (bias : Biases) :=
  run i.app (relocated i ps bias) (dsoStep i bias (relocated i ps bias))

def Executed (i : Input) (ps : List Write) (bias : Biases) (ptr : Nat) (r : Result) :=
  Execution i.app (relocated i ps bias) (dsoStep i bias (relocated i ps bias)) ptr r

structure Loaded (raw : Raw) (fs : List File) (i : Input) (ps : List Write) (bias : Biases) : Prop where
  input : Inputs raw fs i
  ready : link i.world i.schedule = .ready ps
  placed : RelayAddress.Admissible i.world.names bias

variable {raw : Raw} {fs : List File} {i : Input} {ps : List Write} {bias : Biases}
  {ptr x : Nat} {t u a b : Target} {e : Edge Target Nat} {f : Frame} {r : Result}

private theorem Loaded.next (c : Loaded raw fs i ps bias)
    (edge : step i ptr (store ps) t = some (.next u)) : MappedTarget fs i u := by
  cases step_iff.mp edge with
  | next _ _ _ slot => exact c.input.mapped_target (RelayLink.store_closed c.ready slot)

theorem Loaded.pair (c : Loaded raw fs i ps bias) (mapped : MappedTarget fs i t)
    (edge : step i ptr (store ps) t = some e) (ax r12 saved : Nat) :
    let start := Cpu.live ⟨address bias t,ptr,ax,r12,some saved⟩
    (∃ mid, machine i ps bias 1 start = some (.live mid) ∧
      0x402000 ≤ mid.pc ∧ mid.pc < 2^47 ∧ mid.di = ptr ∧ mid.r12 = r12 ∧ mid.saved = some saved) ∧
    machine i ps bias 2 start = some (.live (afterTransfer bias ptr ax r12 saved e)) := by
  obtain ⟨mid,first,second,lo,hi,di,reg,stack⟩ :=
    transfer_pair c.input c.input.2.2.2.1 c.ready c.placed (initialWords i bias)
      mapped (step_iff.mp edge) ax r12 saved
  have lower : 0x402000 ≤ address bias t :=
    Nat.le_trans (c.placed.1 _ mapped.1).1 (Nat.le_add_right _ _)
  refine ⟨⟨mid,?_,lo,hi,di,reg,stack⟩,?_⟩ <;>
    simp [machine,relocated,run,tick,Nat.not_lt.mpr lower,Nat.not_lt.mpr lo,first,second]

theorem Loaded.returns (c : Loaded raw fs i ps bias) (mapped : MappedTarget fs i t)
    (done : Terminates (step i ptr (store ps)) t x) (ax r12 saved : Nat) :
    ∃ n, machine i ps bias n (.live ⟨address bias t,ptr,ax,r12,some saved⟩) =
      some (.live ⟨saved,ptr,x,r12,none⟩) := by
  induction done with
  | stop edge => exact ⟨2,(c.pair mapped edge ax r12 saved).2⟩
  | next edge _ ih =>
    obtain ⟨n,tail⟩ := ih (c.next edge)
    exact ⟨2+n,(run_add (c.pair mapped edge ax r12 saved).2 n).trans tail⟩

theorem Loaded.forever (c : Loaded raw fs i ps bias) (mapped : MappedTarget fs i t)
    (loop : Infinite (step i ptr (store ps)) t) (ax r12 saved : Nat) :
    Forever i.app (relocated i ps bias) (dsoStep i bias (relocated i ps bias))
      (.live ⟨address bias t,ptr,ax,r12,some saved⟩) ptr r12 saved := by
  obtain ⟨targets,rfl,edges⟩ := loop
  let atEntry := fun n => Cpu.live ⟨address bias (targets n),ptr,ax,r12,some saved⟩
  have maps (n) : MappedTarget fs i (targets n) := by
    cases n with
    | zero => exact mapped
    | succ j => exact c.next (edges j)
  have even (n) : machine i ps bias (2*n) (atEntry 0) = some (atEntry n) := by
    induction n with
    | zero => rfl
    | succ n ih =>
      rw [Nat.mul_succ]
      exact (run_add ih 2).trans (c.pair (maps n) (edges n) ax r12 saved).2
  refine ⟨0,?_⟩
  intro k
  rw [Nat.zero_add]
  let n := k / 2
  have parity : k = 2*n ∨ k = 2*n+1 := by omega
  rcases parity with h | h
  · rw [h]
    exact ⟨_,even n,Nat.le_trans (c.placed.1 _ (maps n).1).1 (Nat.le_add_right _ _),
      (maps n).canonical c.placed,rfl,rfl,rfl⟩
  · rw [h,run_add (even n)]
    exact (c.pair (maps n) (edges n) ax r12 saved).1

theorem Loaded.executes (c : Loaded raw fs i ps bias) (start : Start i (store ps) f a b)
    (obs : Observed (step i f.ptr (store ps)) a b r) : Executed i ps bias f.ptr r := by
  obtain ⟨_,code,slotA,slotB⟩ := start
  obtain ⟨ma,_,gotA⟩ := physical_hit c.input c.input.2.2.2.1 c.ready c.placed
    (initialWords i bias) slotA
  obtain ⟨mb,_,gotB⟩ := physical_hit c.input c.input.2.2.2.1 c.ready c.placed
    (initialWords i bias) slotB
  change relocated i ps bias (0 + f.left.got) = _ at gotA
  change relocated i ps bias (0 + f.right.got) = _ at gotB
  rw [Nat.zero_add] at gotA gotB
  intro di ax r12
  let body := dsoStep i bias (relocated i ps bias)
  have enters := RelayCPU.enters_first (body := body) code gotA di ax r12
  have first {x} (fin : Terminates (step i f.ptr (store ps)) a x) :
      ∃ n, machine i ps bias n (.live ⟨i.app.entry,di,ax,r12,none⟩) =
        some (.live ⟨i.app.entry+12,f.ptr,x,r12,none⟩) := by
    obtain ⟨n,h⟩ := c.returns ma fin ax r12 (i.app.entry+12)
    exact ⟨3+n,(run_add enters n).trans h⟩
  cases obs with
  | cycleFirst loop =>
    exact (c.forever ma loop ax r12 (i.app.entry+12)).prepend enters
  | @cycleSecond x fin loop =>
    obtain ⟨n,ret⟩ := first fin
    have enter := (run_add ret 4).trans (RelayCPU.enters_second code gotB x r12)
    exact ⟨⟨n,ret⟩,(c.forever mb loop x x (i.app.entry+27)).prepend enter⟩
  | @returned x y fin second =>
    obtain ⟨n,ret⟩ := first fin
    have enter := (run_add ret 4).trans (RelayCPU.enters_second code gotB x r12)
    obtain ⟨m,last⟩ := c.returns mb second x x (i.app.entry+27)
    have retB := (run_add enter m).trans last
    rw [Nat.add_assoc] at retB
    exact ⟨n,4+m,ret,retB,(run_add retB 5).trans (RelayCPU.exits code x y)⟩

theorem files_to_execution (ok : inspect raw fs = some (.ran ps r)) :
    ∃ i f a b, Inputs raw fs i ∧ link i.world i.schedule = .ready ps ∧
      Start i (store ps) f a b ∧ Observed (step i f.ptr (store ps)) a b r ∧
      (∀ bias, RelayAddress.Admissible i.world.names bias → Executed i ps bias f.ptr r) ∧
      (∃ bias, RelayAddress.Admissible i.world.names bias ∧ Executed i ps bias f.ptr r) := by
  obtain ⟨i,input,ready,f,a,b,start,obs⟩ := ran_iff.mp ok
  have all (bias) (h : RelayAddress.Admissible i.world.names bias) :
      Executed i ps bias f.ptr r :=
    Loaded.executes (Loaded.mk input ready h) start obs
  refine ⟨i,f,a,b,input,ready,start,obs,all,?_⟩
  obtain ⟨bias,h⟩ := RelayAddress.admissible_exists input.2.2.2.2.2.2
  exact ⟨bias,h,all bias h⟩

theorem Executed.diverges_iff (exec : Executed i ps bias ptr r) (di ax r12 : Nat) :
    r.exitCode = none ↔
    ∀ n, ∃ regs, machine i ps bias n (.live ⟨i.app.entry,di,ax,r12,none⟩) = some (.live regs) := by
  have obs := exec di ax r12
  cases r with
  | cycleFirst => exact ⟨fun _ => Forever.live obs,fun _ => rfl⟩
  | cycleSecond x => exact ⟨fun _ => Forever.live obs.2,fun _ => rfl⟩
  | returned x y =>
    obtain ⟨n,k,_,_,stop⟩ := obs
    constructor
    · intro h
      cases h
    · intro h
      obtain ⟨_,e⟩ := h (n+k+5)
      cases Option.some.inj (stop.symm.trans e)

end AbiLean.RelayFiles
