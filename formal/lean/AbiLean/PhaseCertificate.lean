/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseScope
import AbiLean.PhaseStop

/-!
# End-to-end correspondence with loader initialization writes

The observed semantics uses the actual initialization and relocation
trace as the write history for the machine. The executable computes
the client report by projection. The proof identifies their full
results, including refusals and the partial trace at a missing name.
-/
namespace AbiLean.PhaseCertificate
open PhaseData PhaseFiles PhaseCheck PhaseScope
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open LiveInstall (Order)
open OwnerLoss (Witness ExitWitness)

def Local (o : Order) (v : Policy) (m : Mode) (b : Bases) (z : Nat) (r : Report) :
    Option Inputs → Trace → Prop
  | none,none => r = ⟨none,.dependency⟩
  | some x,some t => PhaseMachine.Run o (v x) x b z t ∧ PhaseStop.finish x b m r t
  | _,_ => False

def Observed (o : Order) (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (m : Mode) (b : Bases) (z : Nat) (t : Trace) (r : Report) :=
  ∃ input, Selected h s pre b z input ∧ Local o v m b z r input t

def Execution (o : Order) (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (m : Mode) (b : Bases) (z : Nat) (r : Report) :=
  ∃ t, Observed o v h s pre m b z t r

variable {o i : Order} {v j : Policy} {h h' : Host} {s s' : Search} {pre post : Option File}
  {m n : Mode} {a b : Bases} {z z' : Nat} {input : Option Inputs} {t : Trace} {r : Report}
  {x y status : Nat}

theorem local_iff (placed : Placed b) (sel : Selected h s pre b z input) :
    Local o v m b z r input t ↔
      trace o v b z input = some t ∧ OwnerSearch.inspect h s pre m = some r := by
  cases input with
  | none =>
    cases sel with
    | absent main miss valid =>
      rw [OwnerSearch.inspect_of main,OwnerPath.select_iff.mpr miss,
        OwnerCertificate.absent main valid]
      cases t <;> simp only [Local,trace,Option.some.injEq,true_and,reduceCtorEq,false_and]
      exact eq_comm
  | some family =>
    have ok := sel.safe placed
    cases t with
    | none =>
      simp only [Local,trace,PhaseMachine.drive_eq ok,Option.map_some,Option.some.injEq,reduceCtorEq,false_and]
    | some t =>
      rw [Local,trace,Option.map_eq_some]
      simp only [Option.some.injEq,exists_eq_right,PhaseMachine.drive_iff ok]
      apply and_congr_right
      intro run
      cases sel with
      | single main pick plain file _ =>
        subst pre
        rw [OwnerSearch.inspect_of main,OwnerPath.select_iff.mpr pick]
        exact PhaseStop.single main file ok run
      | dual main pick loaded file extra _ =>
        subst pre
        rw [OwnerSearch.inspect_of main,OwnerPath.select_iff.mpr pick]
        exact PhaseStop.dual main file extra ok run

theorem projection (placed : Placed b) :
    inspect o v h s pre b z m = some (t,r) ↔ Observed o v h s pre m b z t r := by
  rw [factors]
  constructor
  · rintro ⟨⟨_,sel,hit⟩,event⟩
    exact ⟨_,sel,(local_iff placed sel).mpr ⟨hit,event⟩⟩
  · rintro ⟨_,sel,localRun⟩
    obtain ⟨tr,event⟩ := (local_iff placed sel).mp localRun
    exact ⟨⟨_,sel,tr⟩,event⟩

theorem snapshot (placed : Placed b) (dom : Domain h s pre b z) :
    Execution o v h s pre m b z r ↔ OwnerCertificate.Execution h s pre m b r := by
  simp only [Execution,← projection placed]
  exact reports placed dom o v

theorem admitted (run : Execution o v h s pre m b z r) : Domain h s pre b z :=
  let ⟨_,input,sel,_⟩ := run
  ⟨input,sel⟩

theorem coverage (placed : Placed b) (o : Order) (v : Policy) (m : Mode) :
    Domain h s pre b z ↔ ∃ t r, Observed o v h s pre m b z t r ∧
      ∀ t' r', Observed o v h s pre m b z t' r' → t = t' ∧ r = r' := by
  constructor
  · intro dom
    obtain ⟨r,prior,_⟩ := (OwnerCertificate.coverage placed m).mp (previous dom)
    obtain ⟨t,run⟩ := (snapshot (o := o) (v := v) placed dom).mpr prior
    exact ⟨t,r,run,fun _ _ other => Prod.mk.inj (Option.some.inj
      (((projection placed).mpr run).symm.trans ((projection placed).mpr other)))⟩
  · rintro ⟨_,_,⟨_,sel,_⟩,_⟩
    exact ⟨_,sel⟩

theorem invariant (p : Placed a) (q : Placed b) (left : Domain h s pre a z)
    (right : Domain h s pre b z') :
    Execution i j h s pre m a z r ↔ Execution o v h s pre m b z' r := by
  rw [snapshot p left,snapshot q right,← OwnerCertificate.projection p,
    ← OwnerCertificate.projection q]

def Runs (o : Order) (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) : List Mode → List Report → Prop
  | [],[] => True
  | m :: ms,r :: rs => Execution o v h s pre m b z r ∧ Runs o v h s pre b z ms rs
  | _,_ => False

theorem rows (placed : Placed b) (dom : Domain h s pre b z)
    (ms : List Mode) (rs : List Report) :
    Runs o v h s pre b z ms rs ↔ OwnerCertificate.Runs h s pre b ms rs := by
  induction ms generalizing rs with
  | nil => cases rs <;> rfl
  | cons m ms ih =>
    cases rs with
    | nil => rfl
    | cons r rs => rw [Runs,OwnerCertificate.Runs,snapshot placed dom,ih]

theorem pair_loss (p : Placed a) (q : Placed b) (o : Order) (v : Policy)
    (old : Execution i j h s pre n a z r) (returned : r.event = .returned x y status)
    (dom : Domain h' s' post b z') :
    (¬ ∃ w, Execution o v h' s' post m b z' w ∧ w.event = .returned x y status) ↔
      ∃ k ∈ AliasContract.catalog, Witness h' s' post m x y k ∧
        ∀ l, Witness h' s' post m x y l → k = l := by
  simp only [snapshot q dom]
  exact OwnerLoss.pair_loss p q ((snapshot p (admitted old)).mp old) returned (previous dom)

theorem exit_loss (p : Placed a) (q : Placed b) (o : Order) (v : Policy)
    (old : Execution i j h s pre n a z r) (returned : r.event = .returned x y status)
    (dom : Domain h' s' post b z') :
    (¬ ∃ w l k, Execution o v h' s' post m b z' w ∧ w.event = .returned l k status) ↔
      ∃ k ∈ AliasExit.catalog, ExitWitness h' s' post m x y k ∧
        ∀ l, ExitWitness h' s' post m x y l → k = l := by
  simp only [snapshot q dom]
  exact OwnerLoss.exit_loss p q ((snapshot p (admitted old)).mp old) returned (previous dom)

end AbiLean.PhaseCertificate
