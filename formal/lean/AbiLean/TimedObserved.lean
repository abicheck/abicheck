/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedContract
import AbiLean.TimedHistory

/-!
# Which first losses were observed in the recorded client?

Compare the identical client request sequence starting at its first
open. The harness may have made one or two publications before then.
Recovery after a refused open need not follow the successful baseline.
-/
namespace AbiLean.TimedObserved
open TimedSession
open TimedContract (Cause Witness Change baselineRows)
open GnuImage (Raw)

def side : Cause → Bool
  | .version r | .symbol r | .word r => r

def selected : Cause → Key
  | .version _ => .wrong
  | .symbol right => if right then .peer else .slot
  | .word _ => .fresh

def ordinal : Cause → Nat
  | .word _ => 1
  | _ => 0

def preparation (k : Cause) : List Row :=
  match k with
  | .word _ => [(.publish .old,.ack),(.publish .fresh,.ack)]
  | _ => [(.publish (selected k),.ack)]

def initial (k : Cause) : State := ⟨some (selected k),none,none⟩

def observed : Cause → List Row
  | .version r => [(.openReader r,.opened .version)]
  | .symbol r => [(.openReader r,.opened .symbol)]
  | .word r => [(.openReader r,.opened .ready),(.read r,.value (if r then 27 else 6))]

def fits (k : Cause) (log : String) : Bool :=
  (parse log).any fun rows => (preparation k ++ observed k).isPrefixOf rows

variable {l r : Raw} {fs : Images} {log : String} {k : Cause} {rows : List Row} {s : State}

theorem prepared (l r : Raw) (fs : Images) (k : Cause) :
    Run l r fs start (preparation k) (initial k) := by
  cases k with
  | word r => exact .cons (.publish _) (.cons (.publish _) (.nil _))
  | symbol r | version r => exact .cons (.publish _) (.nil _)

theorem witness (run : Run l r fs (initial k) (observed k ++ rows) s) :
    Witness l r fs (initial k) (baselineRows (side k)).tail (ordinal k) k := by
  cases k with
  | version right =>
    cases run with
    | cons one _ => exact .here one (.version right)
  | symbol right =>
    cases run with
    | cons one _ => exact .here one (.symbol right)
  | word right =>
    cases run with
    | cons first tail =>
      cases tail with
      | cons one _ =>
        exact .later first (.here one (.word right (by cases right <;> decide)))

def Seen (l r : Raw) (fs : Images) (k : Cause) (log : String) :=
  ∃ tail s, parse log = some (preparation k ++ (observed k ++ tail)) ∧
    Run l r fs (initial k) (observed k ++ tail) s ∧
    Witness l r fs (initial k) (baselineRows (side k)).tail (ordinal k) k

theorem seen (ok : Certified l r fs log) (hit : fits k log = true) : Seen l r fs k log := by
  obtain ⟨actual,s,parsed,run,_⟩ := ok
  simp only [fits,parsed,Option.any] at hit
  have sub : preparation k ++ observed k <+: actual := List.isPrefixOf_iff_prefix.mp hit
  obtain ⟨tail,eq⟩ := sub
  rw [List.append_assoc] at eq
  subst actual
  obtain ⟨mid,pre,rest⟩ := Run.append_iff.mp run
  cases pre.unique (prepared l r fs k)
  exact ⟨_,_,parsed,rest,witness rest⟩

theorem covered {logs : List String} (cert : ∀ log ∈ logs, Certified l r fs log)
    (hit : ∀ k ∈ TimedContract.causes, logs.any (fits k) = true) (k : Cause) :
    ∃ log ∈ logs, Seen l r fs k log := by
  obtain ⟨log,mem,ok⟩ := List.any_eq_true.mp (hit k (TimedContract.member k))
  exact ⟨log,mem,seen (cert log mem) ok⟩

end AbiLean.TimedObserved
