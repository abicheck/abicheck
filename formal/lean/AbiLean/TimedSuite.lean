/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedObserved

/-!
# A finite decision procedure for preservation of every successful schedule

Five persistent provider keys and two readers give ten cold reads. One
extra read of B after writing unequal words to the mutable object tells
whether B consults the live second word or the frozen first. All probes
start empty. Only old successes are obligations for directional refinement.
-/
namespace AbiLean.TimedSuite
open GnuImage (Raw)
open TimedSession
open TimedContract
open TimedLookup (Status)

structure Probe where
  key : Key
  right : Bool
  write : Bool
  deriving DecidableEq, Repr

def suite : List Probe :=
  [⟨.old,false,false⟩,⟨.old,true,false⟩,⟨.fresh,false,false⟩,⟨.fresh,true,false⟩,
   ⟨.slot,false,false⟩,⟨.slot,true,false⟩,⟨.peer,false,false⟩,⟨.peer,true,false⟩,
   ⟨.wrong,false,false⟩,⟨.wrong,true,false⟩,⟨.old,true,true⟩]

theorem eleven : suite.length = 11 ∧ suite.Nodup := by decide +kernel

theorem cold (k : Key) (r : Bool) : Probe.mk k r false ∈ suite := by
  cases k <;> cases r <;> decide

def trial (p : Probe) (x : Nat) : List Row :=
  [(.publish p.key,.ack)] ++ (if p.write then [(.write 6 27,.ack)] else []) ++
    [(.openReader p.right,.opened .ready),(.read p.right,.value x),(.close p.right,.ack)]

def status (c : Catalog) (k : Key) (r : Bool) : Status :=
  if r then (c k).b else (c k).a

def number (c : Catalog) (p : Probe) : Nat :=
  let v := current c p.key (if p.write then some (6,27) else none)
  if p.right && (c p.key).q == 12288 then v.2 else v.1

def done (p : Probe) : State :=
  ⟨some p.key,if p.write then some (6,27) else none,none⟩

def check (a b : Catalog) (p : Probe) : Bool :=
  decide (status a p.key p.right = .ready →
    status b p.key p.right = .ready ∧ number b p = number a p)

def all (a b : Catalog) : Bool := suite.all (check a b)

def Preserves (l r : Raw) (fs gs : Images) :=
  ∀ rows t, Run l r fs start rows t → Good rows = true → ∃ u, Run l r gs start rows u

variable {l r : Raw} {fs gs : Images} {a b : Catalog} {p : Probe} {x : Nat} {s t : State}

theorem success_trial (p : Probe) (x : Nat) : Good (trial p x) = true := by
  unfold trial
  split <;> rfl

theorem trial_iff (ok : Summarizes l r fs a) :
    Run l r fs start (trial p x) t ↔
      status a p.key p.right = .ready ∧ number a p = x ∧ t = done p := by
  rw [← execute_iff ok]
  obtain ⟨k,r,w⟩ := p
  cases r <;> cases w <;>
    simp [trial,execute,step,start,select,Lease.has,Lease.set,release,bindResult,status,
      done,TimedSession.read,number,eq_comm (a := t)] <;>
    split <;> simp_all [and_comm]

theorem check_iff (old : Summarizes l r fs a) (new : Summarizes l r gs b) :
    check a b p = true ↔
      ∀ x t, Run l r fs start (trial p x) t → ∃ u, Run l r gs start (trial p x) u := by
  simp only [check,decide_eq_true_eq,trial_iff old,trial_iff new]
  constructor
  · rintro yes _ _ ⟨ok,rfl,_⟩
    exact ⟨_,(yes ok).1,(yes ok).2,rfl⟩
  · intro ok ready
    obtain ⟨_,opened,word,_⟩ := ok _ _ ⟨ready,rfl,rfl⟩
    exact ⟨opened,word⟩

theorem agrees (pass : all a b = true) (k : Key) (right : Bool)
    (ok : status a k right = .ready) :
    status b k right = .ready ∧
      ∀ now frozen, TimedSession.read b ⟨none,now,none⟩ ⟨k,frozen,false,false⟩ right =
        TimedSession.read a ⟨none,now,none⟩ ⟨k,frozen,false,false⟩ right := by
  have eq := List.all_eq_true.mp pass
  have yes := of_decide_eq_true (eq _ (cold k right)) ok
  refine ⟨yes.1,?_⟩
  intro now frozen
  have base := yes.2
  by_cases mutable : k = .old
  · subst k
    cases right with
    | false =>
      cases frozen <;> simp [TimedSession.read,current] <;>
        simpa [number,current] using base
    | true =>
      have mark := (of_decide_eq_true (eq ⟨.old,true,true⟩ (by decide)) ok).2
      by_cases left : (a .old).q = 12288 <;> by_cases other : (b .old).q = 12288 <;>
        simp [number,current,TimedSession.read,left,other] at mark base ⊢
      · cases now <;> simp [base]
      · cases frozen <;> simp [base]
  · simpa [number,TimedSession.read,current,mutable] using base

theorem replay (old : Summarizes l r fs a) (new : Summarizes l r gs b)
    (pass : all a b = true) {rows : List Row}
    (run : Run l r fs s rows t) (good : Good rows = true) (live : Ready l r fs s) :
    Run l r gs s rows t := by
  induction run with
  | nil => exact .nil _
  | @cons s t u row _ one _ ih =>
    simp only [Good,List.all_cons,Bool.and_eq_true] at good
    refine .cons ?_ (ih good.2 (one.ready live))
    cases one with
    | publish k => exact .publish k
    | write ha hb => exact .write ha hb
    | close pin held => exact .close pin held
    | @acquire p right st source free bind =>
      have ok := good.1
      cases st <;> try contradiction
      refine .acquire source free ((bind_iff (new _)).mpr ?_)
      exact (agrees pass p.key right ((bind_iff (old _)).mp bind)).1
    | @call p right x pin held value =>
      obtain ⟨i,valid,ready⟩ := live p pin right held
      have ok : status a p.key right = .ready := by
        obtain ⟨_,j,other,h⟩ := summary_iff.mp (old p.key)
        cases valid.unique other
        unfold status
        rw [← h]
        cases right <;> exact ready
      refine .call pin held ((value_iff new).mpr ?_)
      have base := (value_iff old).mp value
      exact ((agrees pass p.key right ok).2 s.old p.atOpen).trans base

theorem complete_iff (old : Summarizes l r fs a) (new : Summarizes l r gs b) :
    all a b = true ↔ Preserves l r fs gs := by
  constructor
  · exact fun pass _ _ run good => ⟨_,replay old new pass run good (Run.nil start).live⟩
  · intro every
    exact List.all_eq_true.mpr fun q _ =>
      (check_iff old new).mpr fun y t ok => every _ t ok (success_trial q y)

/-- If there is any loss, one of the eleven closed baseline scripts of
at most five commands already exhibits a genuine first local witness. -/
theorem short_iff (old : Summarizes l r fs a) (new : Summarizes l r gs b) :
    (¬ Preserves l r fs gs) ↔
      ∃ p ∈ suite, ∃ x t n k, (trial p x).length ≤ 5 ∧ t.pin = none ∧
        Run l r fs start (trial p x) t ∧
        compare a b ((trial p x).map Prod.fst) = some (.loss n k) ∧
        Witness l r gs start (trial p x) n k := by
  constructor
  · rw [← complete_iff old new,all,List.all_eq_true]
    intro fail
    refine Classical.byContradiction fun missing => fail fun p mem => ?_
    refine (check_iff old new).mpr fun x t ok => Classical.byContradiction fun bad => ?_
    obtain ⟨n,k,w,_⟩ := (TimedContract.complete old new ok (success_trial p x)).mp bad
    have size : (trial p x).length ≤ 5 := by unfold trial; split <;> simp
    have final : t.pin = none := by rw [((trial_iff old).mp ok).2.2]; rfl
    exact missing ⟨p,mem,x,t,n,k,size,final,ok,
      (loss_iff old new ok (success_trial p x)).mpr w,w⟩
  · rintro ⟨p,_,x,t,n,k,_,_,ok,diff,_⟩ preserved
    have pass := (complete_iff old new).mpr preserved
    have keep := (kept_iff old new ok (success_trial p x)).mpr
      (replay old new pass ok (success_trial p x) (Run.nil start).live)
    rw [keep] at diff
    cases diff

end AbiLean.TimedSuite
