/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedSuite

/-!
# When a set of native transcripts contains a complete family of tests

Only successful prefixes are obligations. The comparison replays the
commands against a candidate provider family within the same semantics.
A recorded trace need not be a successful baseline to have useful prefixes.
-/
namespace AbiLean.TimedBasis
open GnuImage (Raw)
open TimedSession
open TimedContract
open TimedSuite (Probe suite status number Preserves)

def initial (p : Probe) (x : Nat) : List Row :=
  (if p.key = .fresh then [(.publish .old,.ack)] else []) ++
    [(.publish p.key,.ack)] ++ (if p.write then [(.write 6 27,.ack)] else []) ++
    [(.openReader p.right,.opened .ready),(.read p.right,.value x)]

def required (a : Catalog) := suite.filter fun p => status a p.key p.right == .ready

def has (a : Catalog) (p : Probe) (log : String) : Bool :=
  (parse log).any fun rows => (initial p (number a p)).isPrefixOf rows

def covers (a : Catalog) (logs : List String) : Bool :=
  (required a).all fun p => logs.any (has a p)

def Replays (l r : Raw) (gs : Images) (logs : List String) :=
  ∀ log ∈ logs, ∀ rows tail, parse log = some (rows ++ tail) → Good rows = true →
    ∃ u, Run l r gs start rows u

variable {l r : Raw} {fs gs : Images} {a b : Catalog} {logs : List String}
  {p : Probe} {x : Nat} {s : State}

theorem good (p : Probe) (x : Nat) : Good (initial p x) = true := by
  unfold initial
  split <;> split <;> rfl

theorem result (ok : Summarizes l r gs b) (run : Run l r gs start (initial p x) s) :
    status b p.key p.right = .ready ∧ number b p = x := by
  rw [← execute_iff ok] at run
  obtain ⟨k,r,w⟩ := p
  by_cases h : k = .fresh <;> cases r <;> cases w <;>
    simp [initial,h,execute,step,start,select,Lease.has,Lease.set,bindResult,status,
      TimedSession.read,number] at run ⊢ <;>
    split at run <;> simp_all

theorem exact_iff (old : Summarizes l r fs a) (new : Summarizes l r gs b)
    (checked : ∀ log ∈ logs, Certified l r fs log) (hits : covers a logs = true) :
    Preserves l r fs gs ↔ Replays l r gs logs := by
  constructor
  · intro every log mem rows tail split yes
    obtain ⟨_,_,parsed,run,_⟩ := checked log mem
    cases Option.some.inj (parsed.symm.trans split)
    obtain ⟨_,history,_⟩ := Run.append_iff.mp run
    exact every _ _ history yes
  · intro replay
    apply (TimedSuite.complete_iff old new).mp
    apply List.all_eq_true.mpr
    intro p mem
    apply decide_eq_true
    intro ready
    have need : p ∈ required a := List.mem_filter.mpr ⟨mem,beq_iff_eq.mpr ready⟩
    obtain ⟨log,inLog,yes⟩ := List.any_eq_true.mp (List.all_eq_true.mp hits p need)
    unfold has at yes
    cases parsed : parse log with
    | none => simp [parsed] at yes
    | some rows =>
      simp only [parsed,Option.any] at yes
      obtain ⟨tail,rfl⟩ := List.isPrefixOf_iff_prefix.mp yes
      obtain ⟨_,run⟩ := replay log inLog _ tail parsed (good _ _)
      exact result new run

end AbiLean.TimedBasis
