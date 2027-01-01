/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseFiles

/-!
# A trace inspector for selected images

Run with any prescribed cache policy. The ordinary policy chooses
objects by the current eager relocation index. A successful outer
option with no trace represents a missing dependency.
-/
namespace AbiLean.PhaseCheck
open PhaseData
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerPlacement (Bases)
open OwnerModel (Report)
open PageModel (Mode)
open RelayFiles (File)
open LiveInstall (Order)

abbrev Policy := Inputs → PhaseSchedule.Visit
abbrev Trace := Option PhaseMachine.Trace

def ordinary : Policy := fun x => PhaseSchedule.byObject x.extra.isSome

def trace (o : Order) (v : Policy) (b : Bases) (z : Nat) : Option Inputs → Option Trace
  | none => some none
  | some x => some <$> PhaseMachine.drive o (v x) x b z

def inspect (o : Order) (v : Policy) (h : Host) (s : Search) (pre : Option File)
    (b : Bases) (z : Nat) (m : Mode) : Option (Trace × Report) := do
  let input ← PhaseFiles.parse h s pre b z
  let t ← trace o v b z input
  let report ← OwnerSearch.inspect h s pre m
  return (t,report)

end AbiLean.PhaseCheck
