/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealCertificate

/-!
# Exact quotient by the ordered marks of the startup protocol

Marks retain object roles and the winners of individual requests.
The public observation here drops addresses and the client's exit.
No bound on the number of files or directories is used.
-/
namespace AbiLean.SealAtlas
open SealScript
open PhaseData (Inputs)
open OwnerPlacement (Bases)

inductive Kind where
  | absent
  | version
  | peer
  | slot (prior : Bool)
  | single
  | dual (a z : Bool)
  deriving Repr, DecidableEq

def classify : Option Inputs → Kind
  | none => .absent
  | some x =>
    let d := SealLookup.choose x
    match d.stop with
    | .version => .version
    | .missingPeer => .peer
    | .missingSlot => .slot d.right
    | .ready .. => if x.extra.isSome then .dual d.left d.right else .single

def catalog : List Kind :=
  [.absent,.version,.peer,.slot false,.slot true,.single,
   .dual false false,.dual false true,.dual true false,.dual true true]

def encode (k : Kind) : List Mark :=
  let start : List Mark := [.check .app .right,.check .app .left,.check .left .owner]
  let enter := start ++ [.check .right .owner,.beginObject .owner,.seal .owner,.beginObject .right]
  let second := fun z => enter ++ [.bind .peer (winner z),.seal .right,.beginObject .left]
  let ready := fun a z => second z ++ [.bind .slot (winner a),.seal .left]
  let app : List Mark := [.beginObject .app,.bind .readA .left,.bind .readB .right,.seal .app]
  match k with
  | .absent => [.absent]
  | .version => start ++ [.reject .left,.check .right .owner,.reject .right]
  | .peer => enter ++ [.missing .peer]
  | .slot z => second z ++ [.missing .slot]
  | .single => ready false false ++ app
  | .dual a z => ready a z ++ [.beginObject .extra,.seal .extra] ++ app

theorem complete (k : Kind) : k ∈ catalog := by
  cases k with
  | slot z => cases z <;> decide
  | dual a z => cases a <;> cases z <;> decide
  | _ => decide

theorem shape : catalog.length = 10 ∧ catalog.Nodup := by decide

def decode (ms : List Mark) := catalog.find? fun k => encode k == ms

set_option maxHeartbeats 1500000 in
theorem inverse (k : Kind) : decode (encode k) = some k := by
  cases k with
  | slot z => cases z <;> decide
  | dual a z => cases a <;> cases z <;> decide
  | _ => decide

theorem distinct {k l : Kind} : encode k = encode l ↔ k = l :=
  ⟨fun eq => Option.some.inj ((inverse k).symm.trans ((congrArg decode eq).trans (inverse l))),
    congrArg encode⟩

theorem factors (b : Bases) (i : Option Inputs) : marks b i = encode (classify i) := by
  cases i with
  | none => rfl
  | some x =>
    unfold marks
    simp only [script, classify]
    cases h : x.extra with
    | some t =>
      generalize SealLookup.choose x = d
      rcases d with ⟨a,z,s⟩
      cases s <;> simp only [stages,SealScript.optional,h] <;> rfl
    | none =>
      have val : (SealLookup.choose x).left = false ∧ (SealLookup.choose x).right = false := by
        simp [SealLookup.choose,h]
      generalize SealLookup.choose x = d at val ⊢
      rcases d with ⟨a,z,s⟩
      change a = false ∧ z = false at val
      obtain ⟨rfl,rfl⟩ := val
      cases s <;> simp only [stages,SealScript.optional,h] <;> rfl

theorem same_iff (b c : Bases) (i j : Option Inputs) :
    marks b i = marks c j ↔ classify i = classify j := by
  rw [factors,factors,distinct]

end AbiLean.SealAtlas
