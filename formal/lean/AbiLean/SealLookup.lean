/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseDelta

/-!
# Startup decisions seen by the two readers

The direction of a version check is independent of relocation order.
Keep the winner of the right request even if lookup of the left one
fails. In particular, this information cannot come from a successful
call report on such a run.
-/
namespace AbiLean.SealLookup
open PhaseData (Inputs Valid tape)
open LivePlan (Status)
open OwnerPlacement (Bases origin)
open AliasFiles (Data)
open DataPlan (Patch)
open LiveSpace (Site)

structure Decisions where
  left : Bool
  right : Bool
  stop : Status
  deriving Repr, DecidableEq

def choose (x : Inputs) : Decisions :=
  let a := x.extra.any (OwnerLink.left x.u)
  let z := x.extra.any (OwnerLink.right x.u)
  let stop :=
    if x.u.a.requirement.version ≠ x.d.slot.key.version then Status.version
    else if z = false ∧ x.u.b.request.key ≠ x.d.peer.key then .missingPeer
    else if a = false ∧ x.u.a.request.key ≠ x.d.slot.key then .missingSlot
    else .ready a z
  ⟨a,z,stop⟩

def relative (d : Data) (bias : Nat) : List Patch :=
  [⟨bias+8192,bias+d.p⟩,⟨bias+8200,bias+d.q⟩]

def peer (x : Inputs) (b : Bases) (z : Bool) : Patch :=
  ⟨b.right+x.u.b.request.got,origin b z+8200⟩

def slot (x : Inputs) (b : Bases) (a : Bool) : Patch :=
  ⟨b.left+x.u.a.request.got,origin b a+8192⟩

def jumpA (x : Inputs) (b : Bases) : Patch := ⟨x.u.frame.left.got,b.left+x.u.symA.value⟩
def jumpB (x : Inputs) (b : Bases) : Patch := ⟨x.u.frame.right.got,b.right+x.u.symB.value⟩

def earlier (x : Inputs) (b : Bases) :=
  match x.extra with
  | none => []
  | some t => relative t b.extra

def writes (x : Inputs) (b : Bases) (d : Decisions) :=
  let provider := relative x.d b.owner
  match d.stop with
  | .version => []
  | .missingPeer => provider
  | .missingSlot => provider ++ [peer x b d.right]
  | .ready .. =>
    provider ++ [peer x b d.right, slot x b d.left] ++ earlier x b ++ [jumpA x b,jumpB x b]

/-- Compare with the graph-wide version test, ordered resolution and
physical relocation of the actual RELA records, including partial stops. -/
theorem matches_tape {x : Inputs} (good : Valid x) (b : Bases) :
    tape x b = ⟨writes x b (choose x),(choose x).stop⟩ := by
  rcases x with ⟨u,d,_|t⟩
  · obtain ⟨⟨_,main⟩,⟨_,file⟩,_⟩ := good
    have ver : d.lib.versions = [d.slot.key.version] := file.2.1.exports.2.2.1
    change LivePlan.single u d b = _
    rw [LivePlan.single_eq main file]
    simp only [choose,Option.any_none,Bool.false_eq_true, true_and,
      ver,List.mem_singleton,ne_eq]
    split
    · rfl
    split
    · rfl
    split <;> rfl
  · obtain ⟨⟨_,main⟩,⟨_,file⟩,more⟩ := good
    obtain ⟨_,pre⟩ := more t rfl
    change LivePlan.dual u d t b = _
    rw [LivePlan.dual_eq main file pre]
    simp only [choose,Option.any_some,OwnerLink.NoPeer,OwnerLink.NoSlot]
    split
    · rfl
    split
    · rfl
    split <;> rfl

theorem right_iff {x : Inputs} :
    (choose x).right = true ↔ ∃ t, x.extra = some t ∧ t.peer.key = x.u.b.request.key := by
  cases h : x.extra <;> simp [choose,h,OwnerLink.right]

theorem left_iff {x : Inputs} :
    (choose x).left = true ↔ ∃ t, x.extra = some t ∧ t.slot.key = x.u.a.request.key := by
  cases h : x.extra <;> simp [choose,h,OwnerLink.left]

end AbiLean.SealLookup
