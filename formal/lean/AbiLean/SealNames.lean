/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealTranscript

/-!
# Connect the fixed spellings in diagnostic text to names in the ELF files

Generic event marks use roles. For the native comparison, check the three
dependency names, both client PLT keys and both reader imports as well.
Directory prefixes are still supplied by the acquisition layer.
-/
namespace AbiLean.SealNames
open AliasFiles (Host Base Primary parseBase)
open OwnerPlacement (Bases)
open OwnerPath (Search)
open OwnerModel (Report)
open RelayFiles (File)
open SealText (Names)
open SealOffsets (Mark)

def bytes (s : String) := s.toUTF8.data.toList

def key (name : String) : NeededBinding.Key := ⟨bytes name,bytes "TAG_1.0"⟩

abbrev Matches (u : Base) :=
  u.first = bytes "libleft.so.1" ∧ u.second = bytes "libright.so.1" ∧
  u.need = bytes "libshared.so.1" ∧ u.a.requirement.version = bytes "TAG_1.0" ∧
  u.frame.left.key = key "read_a" ∧ u.frame.right.key = key "read_b" ∧
  u.a.request.key = key "slot" ∧ u.b.request.key = key "peer"

def named (n : Names) (s : Search) (pre : Option File) : Bool :=
  (n.path .app).endsWith "/client" && (n.path .left).endsWith "/libleft.so.1" &&
  (n.path .right).endsWith "/libright.so.1" &&
  (if (OwnerPath.select s (bytes "libshared.so.1")).isSome then
    (n.path .owner).endsWith "/libshared.so.1" else n.path .owner == "-") &&
  match pre with
  | none => n.path .extra == "-"
  | some f => f.1 == bytes "libbefore.so.1" && (n.path .extra).endsWith "/libbefore.so.1"

def valid (h : Host) := (parseBase h).any fun u => decide (Matches u)

theorem valid_iff {h : Host} :
    valid h = true ↔ ∃ u, Primary h u ∧ Matches u := by
  simp only [valid,← AliasFiles.parseBase_iff]
  cases parseBase h <;> simp

def verify (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat)
    (n : Names) (raw : Array UInt8) (ops : List SealOffsets.Op)
    (tokens : List String) (status : Nat) : Option (List Mark × Report) :=
  if valid h && named n s pre then SealTranscript.verify h s pre b z n raw ops tokens status
  else none

theorem verify_iff {h : Host} {s : Search} {pre : Option File} {b : Bases}
    {z : Nat} {n : Names} {raw : Array UInt8} {ops : List SealOffsets.Op}
    {tokens : List String} {status : Nat} {calls : List Mark} {r : Report}
    (v : PhaseCheck.Policy) :
    verify h s pre b z n raw ops tokens status = some (calls,r) ↔
      (∃ u, Primary h u ∧ Matches u) ∧ named n s pre = true ∧
      SealOffsets.Aligned raw ops calls ∧ OwnerPlacement.Placed b ∧ ∃ ev tail,
        SealCertificate.Observed v h s pre b z PageModel.normal ev r ∧
        ev.map (SealReceipt.render b) = tokens ∧ SealReceipt.code r.event = some status ∧
        SealOffsets.protections ops = SealReceipt.protections b ev ++ tail ∧
        SealReceipt.extras b r.event tail = true ∧ SealText.Suffix raw n b ev calls tail := by
  simp only [verify,Option.ite_none_right_eq_some,Bool.and_eq_true,valid_iff,
    SealTranscript.verify_iff v,and_assoc]

end AbiLean.SealNames
