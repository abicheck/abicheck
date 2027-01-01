/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayCode

/-! Execute a complete catalog using its supplied relocation schedule. -/
namespace AbiLean.RelayFiles
open GnuImage (Raw)
open RelayLink RelayPatch

inductive Reply where
  | dependency (name : DsoLoad.Bytes)
  | version (q : Check)
  | symbol (prior : List Write) (bad : Request)
  | ran (ps : List Write) (r : RelayCalls.Result)
  deriving DecidableEq, Repr

def finish (i : Input) : Report → Option Reply
  | .dependency x => some (.dependency x)
  | .version q => some (.version q)
  | .symbol ps r => some (.symbol ps r)
  | .ready ps => (execute i (store ps)).map (.ran ps)

def evaluate (i : Input) := finish i (link i.world i.schedule)

def inspect (raw : Raw) (fs : List File) := (parseApp raw fs).bind evaluate

inductive Event where
  | rejected (stage : SysvBoundary.Slot)
  | ran (r : RelayCalls.Result)
  deriving DecidableEq, Repr

def event : Reply → Event
  | .dependency _ => .rejected .dependency
  | .version _ => .rejected .versionAdmission
  | .symbol _ _ => .rejected .name
  | .ran _ r => .ran r

end AbiLean.RelayFiles
