/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedBasis

/-!
# Adaptive clients and unbounded silence

The client may keep private state, choose among requests, branch on
replies and take silent internal steps forever. Its rules are independent
of the provider family. Each loader operation still completes in one
transition. This is a directional trace inclusion for successful old
interactions, with no fairness or eventual-return hypothesis.
-/
namespace AbiLean.TimedClient
open GnuImage (Raw)
open TimedSession
open TimedContract (Summarizes Good success)
open TimedSuite (Preserves)

structure Client (α : Type) where
  internal : α → α → Prop
  request : α → Command → Prop
  resume : α → Command → Answer → α → Prop

variable {α : Type} {l r : Raw} {fs gs : Images} {a b : Catalog}

def Tick (l r : Raw) (fs : Images) (c : Client α) (i j : α) (s t : State) :
    Option Row → Prop
  | none => c.internal i j ∧ t = s
  | some z => c.request i z.1 ∧ Step l r fs s z t ∧ c.resume i z.1 z.2 j ∧ success z.2 = true

def Path (l r : Raw) (fs : Images) (c : Client α) (ctrl : Nat → α)
    (out : Nat → Option Row) (mem : Nat → State) :=
  ∀ n, Tick l r fs c (ctrl n) (ctrl (n+1)) (mem n) (mem (n+1)) (out n)

def Allows (l r : Raw) (fs : Images) (c : Client α) (ctrl : Nat → α)
    (out : Nat → Option Row) :=
  ∃ mem, mem 0 = start ∧ Path l r fs c ctrl out mem

def Includes (l r : Raw) (fs gs : Images) :=
  ∀ (β : Type) (c : Client β) ctrl out,
    Allows l r fs c ctrl out → Allows l r gs c ctrl out

theorem lift (old : Summarizes l r fs a) (new : Summarizes l r gs b)
    (pass : TimedSuite.all a b = true) : Includes l r fs gs := by
  rintro β c ctrl out ⟨mem,init,path⟩
  have live (n : Nat) : Ready l r fs (mem n) := by
    induction n with
    | zero => rw [init]; exact (Run.nil start).live
    | succ n ih =>
      have tick := path n
      cases e : out n <;> rw [e] at tick
      · rw [tick.2]; exact ih
      · exact tick.2.1.ready ih
  refine ⟨mem,init,?_⟩
  intro n
  have tick := path n
  cases e : out n with
  | none => rw [e] at tick; exact tick
  | some row =>
    rw [e] at tick
    obtain ⟨ask,doStep,answer,ok⟩ := tick
    have one := TimedSuite.replay old new pass (.cons doStep (.nil _))
      (by simpa [Good] using ok) (live n)
    cases one with
    | cons edge rest =>
      cases rest
      exact ⟨ask,edge,answer,ok⟩

/-- A single permissive controller suffices to reflect any finite trace.
Padding by silent client steps does not require another loader command. -/
def free : Client Unit := ⟨fun _ _ => True, fun _ _ => True, fun _ _ _ _ => True⟩
def padded (l r : Raw) (fs : Images) (s : State) (xs : List Row) :=
  ∃ mem, mem 0 = s ∧ Path l r fs free (fun _ => ()) (fun n => xs[n]?) mem

theorem pad {s t : State} {rows : List Row} (run : Run l r fs s rows t)
    (ok : Good rows = true) : padded l r fs s rows := by
  induction run with
  | nil s =>
    refine ⟨fun _ => s,rfl,?_⟩
    intro n
    simp [Tick,free]
  | @cons s t u row _ one _ ih =>
    simp only [Good,List.all_cons,Bool.and_eq_true] at ok
    obtain ⟨mem,first,path⟩ := ih ok.2
    refine ⟨fun n => Nat.casesOn n s mem,rfl,?_⟩
    intro n
    cases n with
    | zero =>
      simp [Tick,free,first,ok.1]
      exact one
    | succ n => simpa using path n

theorem unpad {s : State} {rows : List Row} (live : padded l r fs s rows) :
    ∃ t, Run l r fs s rows t := by
  induction rows generalizing s with
  | nil => exact ⟨_,.nil _⟩
  | cons row xs ih =>
    obtain ⟨mem,rfl,path⟩ := live
    have next : padded l r fs (mem 1) xs :=
      ⟨fun n => mem (n+1),rfl,fun n => by simpa using path (n+1)⟩
    obtain ⟨t,rest⟩ := ih next
    have first := path 0
    simp [Tick,free] at first
    exact ⟨t,.cons first.1 rest⟩

theorem exact_iff (old : Summarizes l r fs a) (new : Summarizes l r gs b) :
    TimedSuite.all a b = true ↔ Includes l r fs gs := by
  refine ⟨lift old new,?_⟩
  intro lift
  apply (TimedSuite.complete_iff old new).mpr
  intro rows t run ok
  exact unpad (lift Unit free (fun _ => ()) (fun n => rows[n]?) (pad run ok))

theorem replay_iff (old : Summarizes l r fs a) (new : Summarizes l r gs b)
    {logs : List String} (checked : ∀ log ∈ logs, Certified l r fs log)
    (hits : TimedBasis.covers a logs = true) :
    Includes l r fs gs ↔ TimedBasis.Replays l r gs logs :=
  (exact_iff old new).symm.trans
    ((TimedSuite.complete_iff old new).trans (TimedBasis.exact_iff old new checked hits))

end AbiLean.TimedClient
