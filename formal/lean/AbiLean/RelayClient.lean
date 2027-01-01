/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayCode

/-!
# Caller instructions and tail transfers

The application steps one decoded instruction at a time. In the provider
graph, one step represents a tail transfer or a returning leaf. A provider
has one live continuation, which a tail transfer never replaces. An unknown
instruction, missing slot or unsupported provider has no transition.
-/
namespace AbiLean.RelayFiles
open GnuImage (Image read)
open NeededBinding (Target)
open NeededMachine (Regs caller shifted result)
open RelayPatch (Store)
open RelayWalk (Edge Terminates Infinite)

inductive ClientState where
  | client (registers : Regs)
  | relay (target : Target) (di ax r12 saved : Nat)
  | exited (status : Nat)
  deriving DecidableEq, Repr

def ClientState.live : ClientState → Prop
  | .exited _ => False
  | _ => True

def clientStep (app : Image) (m : Store) (edge : Target → Option (Edge Target Nat)) :
    ClientState → Option ClientState
  | .exited _ => none
  | .relay t di ax r12 saved => do
    match ← edge t with
    | .next u => return .relay u di ax r12 saved
    | .stop value => return .client ⟨saved,di,value,r12,none⟩
  | .client s => do
    match ← caller (read app) s.pc with
    | .lea p => return .client {s with pc := s.pc+7, di := p}
    | .call plt =>
      guard (s.saved = none)
      return .client {s with pc := plt, saved := some (s.pc+5)}
    | .jump slot => return .relay (← m (none,slot)) s.di s.ax s.r12 (← s.saved)
    | .save => return .client {s with pc := s.pc+3, r12 := s.ax}
    | .shift => return .client {s with pc := s.pc+4, r12 := shifted s.r12}
    | .add => return .client {s with pc := s.pc+3, ax := (s.ax+s.r12) % 2^32}
    | .arg => return .client {s with pc := s.pc+2, di := s.ax}
    | .number => return .client {s with pc := s.pc+5, ax := 60}
    | .syscall =>
      guard (s.ax = 60)
      return .exited (s.di % 256)
    | .mov .. | .ret => none

def clientRun (app : Image) (m : Store) (edge : Target → Option (Edge Target Nat)) :
    Nat → ClientState → Option ClientState
  | 0, s => some s
  | n+1, s => (clientRun app m edge n s).bind (clientStep app m edge)

/-- An infinite sequence of live transitions from the original state.
After a finite prefix every step preserves the same registers and return
address. The target can still change at every transfer. -/
def ClientCycle (app : Image) (m : Store) (edge : Target → Option (Edge Target Nat))
    (start : ClientState) (di ax r12 saved : Nat) : Prop :=
  ∃ trace : Nat → ClientState, trace 0 = start ∧
    (∀ n, (trace n).live ∧ clientStep app m edge (trace n) = some (trace (n+1))) ∧
    ∃ n, ∀ k, ∃ t, trace (n+k) = .relay t di ax r12 saved

/-- The two return sites expose the words in EAX and the first result in
R12D before the final shift. Only a completed pair reaches the exit syscall. -/
def ClientExecution (app : Image) (ptr : Nat) (m : Store)
    (edge : Target → Option (Edge Target Nat)) (r : RelayCalls.Result) : Prop :=
  ∀ di ax r12,
    let pc := app.entry
    let start := ClientState.client ⟨pc,di,ax,r12,none⟩
    let run := clientRun app m edge
    match r with
    | .cycleFirst => ClientCycle app m edge start ptr ax r12 (pc+12)
    | .cycleSecond x =>
      (∃ n, run n start = some (.client ⟨pc+12,ptr,x,r12,none⟩)) ∧
      ClientCycle app m edge start ptr x x (pc+27)
    | .returned x y =>
      ∃ n k, run n start = some (.client ⟨pc+12,ptr,x,r12,none⟩) ∧
        run (n+k) start = some (.client ⟨pc+27,ptr,y,x,none⟩) ∧
        run (n+k+5) start = some (.exited (result x y % 256))

variable {app : Image} {m : Store} {edge : Target → Option (Edge Target Nat)}
  {s u : ClientState} {di ax r12 saved x n : Nat} {a b : Target}

theorem clientRun_add (before : clientRun app m edge n s = some u) (k : Nat) :
    clientRun app m edge (n+k) s = clientRun app m edge k u := by
  induction k with
  | zero => exact before
  | succ k ih => rw [Nat.add_succ,clientRun,ih]; rfl

theorem relay_returns (done : Terminates edge a x) :
    ∃ k, clientRun app m edge k (.relay a di ax r12 saved) =
      some (.client ⟨saved,di,x,r12,none⟩) := by
  induction done with
  | stop h => exact ⟨1,by simp [clientRun,clientStep,h]⟩
  | @next t w _ h _ ih =>
    obtain ⟨k,tail⟩ := ih
    have transfer : clientRun app m edge 1 (.relay t di ax r12 saved) =
        some (.relay w di ax r12 saved) := by simp [clientRun,clientStep,h]
    exact ⟨1+k,(clientRun_add transfer k).trans tail⟩

theorem relay_forever (loop : Infinite edge a) :
    ClientCycle app m edge (.relay a di ax r12 saved) di ax r12 saved := by
  obtain ⟨targets,rfl,h⟩ := loop
  refine ⟨fun k => .relay (targets k) di ax r12 saved,rfl,?_,0,?_⟩
  · exact fun k => ⟨True.intro,by simp [clientStep,h k]⟩
  · exact fun k => ⟨targets (0+k),rfl⟩

private theorem ClientCycle.prepend (next : clientStep app m edge s = some u)
    (cycle : ClientCycle app m edge u di ax r12 saved) :
    ClientCycle app m edge s di ax r12 saved := by
  obtain ⟨trace,init,steps,n,later⟩ := cycle
  let more : Nat → ClientState := fun k => match k with
    | 0 => s
    | j+1 => trace j
  refine ⟨more,rfl,?_,n+1,?_⟩
  · intro k
    cases k with
    | zero =>
      have live : s.live := by
        cases s with
        | exited => cases next
        | _ => exact True.intro
      exact ⟨live, next.trans (congrArg some init.symm)⟩
    | succ k => exact steps k
  · intro k
    rw [Nat.succ_add]
    exact later k

theorem ClientCycle.prefix_run (before : clientRun app m edge n s = some u)
    (cycle : ClientCycle app m edge u di ax r12 saved) :
    ClientCycle app m edge s di ax r12 saved := by
  induction n generalizing u with
  | zero => cases before; exact cycle
  | succ n ih =>
    obtain ⟨w,early,late⟩ := Option.bind_eq_some.mp before
    exact ih early (cycle.prepend late)

/-- In particular, undefined transitions cannot witness divergence. -/
theorem ClientCycle.progress (cycle : ClientCycle app m edge s di ax r12 saved) (n : Nat) :
    ∃ p q, clientRun app m edge n s = some p ∧ p.live ∧ clientStep app m edge p = some q := by
  obtain ⟨trace,rfl,h,_⟩ := cycle
  refine ⟨trace n,trace (n+1),?_,h n⟩
  induction n with
  | zero => rfl
  | succ n ih => rw [clientRun,ih,Option.some_bind,(h n).2]

theorem execute_client {f : Frame} {r : RelayCalls.Result} (code : Caller app f)
    (gotA : m (none,f.left.got) = some a) (gotB : m (none,f.right.got) = some b)
    (obs : RelayCalls.Observed edge a b r) : ClientExecution app f.ptr m edge r := by
  obtain ⟨⟨leaA,callA,jumpA,_⟩,⟨leaB,callB,jumpB,_⟩,save,shift,add,arg,num,sys,_⟩ := code
  simp only [Nat.add_assoc] at callB
  intro di ax r12
  let pc := app.entry
  let start := ClientState.client ⟨pc,di,ax,r12,none⟩
  let run := clientRun app m edge
  have enterA : run 3 start = some (.relay a f.ptr ax r12 (pc+12)) := by
    simp [run,clientRun,clientStep,guard,start,pc,Nat.add_assoc,leaA,callA,jumpA,gotA]
  have enterB (x : Nat) :
      run 4 (.client ⟨pc+12,f.ptr,x,r12,none⟩) = some (.relay b f.ptr x x (pc+27)) := by
    simp [run,clientRun,clientStep,guard,pc,Nat.add_assoc,save,leaB,callB,jumpB,gotB]
  have finish (x y : Nat) :
      run 5 (.client ⟨pc+27,f.ptr,y,x,none⟩) = some (.exited (result x y % 256)) := by
    simp [run,clientRun,clientStep,guard,pc,Nat.add_assoc,shift,add,arg,num,sys,result]
  have first {x : Nat} (done : Terminates edge a x) :
      ∃ n, run n start = some (.client ⟨pc+12,f.ptr,x,r12,none⟩) := by
    obtain ⟨k,ret⟩ := relay_returns (app := app) (m := m) (di := f.ptr) (ax := ax)
      (r12 := r12) (saved := pc+12) done
    exact ⟨3+k,(clientRun_add enterA k).trans ret⟩
  cases obs with
  | cycleFirst loop =>
    exact ClientCycle.prefix_run enterA (relay_forever loop)
  | @cycleSecond x done loop =>
    obtain ⟨n,ret⟩ := first done
    have second := (clientRun_add ret 4).trans (enterB x)
    exact ⟨⟨n,ret⟩,ClientCycle.prefix_run second (relay_forever loop)⟩
  | @returned x y left right =>
    obtain ⟨n,ret⟩ := first left
    obtain ⟨k,last⟩ := relay_returns (app := app) (m := m) (di := f.ptr) (ax := x)
      (r12 := x) (saved := pc+27) right
    have second := (clientRun_add ret (4+k)).trans ((clientRun_add (enterB x) k).trans last)
    exact ⟨n,4+k,ret,second,(clientRun_add second 5).trans (finish x y)⟩

end AbiLean.RelayFiles
