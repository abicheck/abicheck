/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealOrder
import AbiLean.SealDomain

/-!
# Version diagnostics, binding milestones and page closures

A mark starts a block. A relative relocation has no binding diagnostic.
The reader and client stores follow their own successful binding.
These are assumptions of the event protocol, independently of whether
one concrete implementation emits this projection.
-/
namespace AbiLean.SealScript
open SealLookup SealOrder
open PhaseData (Inputs Valid tape)
open OwnerPlacement (Bases)
open LiveSpace (Site)
open DataPlan (Patch)

inductive Request where
  | peer | slot | readA | readB
  deriving Repr, DecidableEq

inductive Mark where
  | absent
  | check (requester provider : Site)
  | reject (requester : Site)
  | beginObject (who : Site)
  | bind (sym : Request) (winner : Site)
  | missing (sym : Request)
  | seal (who : Site)
  deriving Repr, DecidableEq

abbrev Log := List (Sum Mark Patch)
abbrev Blocks := List (Block Mark)

def lock (b : Bases) : Mark → Option Nat
  | .seal s => some (SealDomain.page b s)
  | _ => none

def winner (prior : Bool) : Site := if prior then .extra else .owner

def emit (m : Mark) : Block Mark := ⟨m,[]⟩

def checks : Blocks :=
  [emit (.check .app .right),emit (.check .app .left),emit (.check .left .owner)]

def optional (x : Inputs) (b : Bases) : Blocks :=
  match x.extra with
  | none => []
  | some t => [⟨.beginObject .extra,relative t b.extra⟩,emit (.seal .extra)]

def stages (x : Inputs) (b : Bases) (d : Decisions) : Blocks :=
  let head := checks ++ [emit (.check .right .owner),
    ⟨.beginObject .owner,relative x.d b.owner⟩,emit (.seal .owner),emit (.beginObject .right)]
  let first : Blocks := [⟨.bind .peer (winner d.right),[peer x b d.right]⟩,
    emit (.seal .right),emit (.beginObject .left)]
  match d.stop with
  | .version => checks ++ [emit (.reject .left), emit (.check .right .owner),emit (.reject .right)]
  | .missingPeer => head ++ [emit (.missing .peer)]
  | .missingSlot => head ++ first ++ [emit (.missing .slot)]
  | .ready .. => head ++ first ++
      [⟨.bind .slot (winner d.left),[slot x b d.left]⟩,emit (.seal .left)] ++
      optional x b ++ [emit (.beginObject .app),⟨.bind .readA .left,[jumpA x b]⟩,
        ⟨.bind .readB .right,[jumpB x b]⟩,emit (.seal .app)]

def script (b : Bases) : Option Inputs → Blocks
  | none => [emit .absent]
  | some x => stages x b (choose x)

def marks (b : Bases) (i : Option Inputs) := (script b i).map Block.mark

variable {x : Inputs} {b : Bases} {es : Log}

theorem stores (x : Inputs) (b : Bases) (d : Decisions) :
    (stages x b d).flatMap Block.stores = writes x b d := by
  rcases x with ⟨_,_,_|_⟩ <;> rcases d with ⟨_,_,s⟩ <;> cases s <;> rfl

theorem erasure (v : Valid x) :
    (script b (some x)).flatMap Block.stores = (tape x b).writes := by
  rw [script,stores,matches_tape v]

theorem compatible (v : Valid x) (log : Realizes (script b (some x)) es) :
    (hidden es).Perm (tape x b).writes := by
  rw [← erasure v]
  exact log.hidden_perm

/-- The version check may produce two separate diagnostics before the
loader exits. A missing slot exposes an already bound peer and its owner. -/
theorem slot_failure (fail : (choose x).stop = .missingSlot) (b : Bases) :
    marks b (some x) =
      [.check .app .right,.check .app .left,.check .left .owner,.check .right .owner,
       .beginObject .owner,.seal .owner,.beginObject .right,
       .bind .peer (winner (choose x).right),.seal .right,.beginObject .left,.missing .slot] := by
  simp only [marks,script,stages,fail]
  rfl

def closed (m : Mark) : List Site :=
  match m with
  | .seal s => [s]
  | _ => []

theorem closures (x : Inputs) (b : Bases) :
    (marks b (some x)).flatMap closed = match (choose x).stop with
    | .version => []
    | .missingPeer => [.owner]
    | .missingSlot => [.owner,.right]
    | .ready .. => [.owner,.right,.left] ++
        (if x.extra.isSome then [.extra] else []) ++ [.app] := by
  unfold marks
  rw [script]
  generalize choose x = d
  rcases x with ⟨_,_,_|_⟩ <;> rcases d with ⟨_,_,s⟩ <;> cases s <;> rfl

theorem ambiguity (b : Bases) (x : Inputs) (reached : (choose x).stop ≠ .version) :
    ¬ Recoverable (script b (some x)) := by
  have mem : (⟨.beginObject .owner,relative x.d b.owner⟩ : Block Mark) ∈ script b (some x) := by
    rw [script,stages]
    split
    · contradiction
    all_goals simp
  intro recov
  have eq := recoverable_iff.mp recov _ mem
    ⟨b.owner+8192,b.owner+x.d.p⟩ (by simp [relative])
    ⟨b.owner+8200,b.owner+x.d.q⟩ (by simp [relative])
  have bad := congrArg Patch.addr eq
  simp at bad

end AbiLean.SealScript
