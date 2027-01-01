/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealCertificate

/-!
# Normalized Linux receipts

The adapter supplies roles for the selected names and a protocol token
for each diagnostic. The evaluator reproduces the tokens and the syscall
ranges independently from the files. Refusal exit codes are profile data.
-/
namespace AbiLean.SealReceipt
open SealScript SealCertificate
open OwnerPlacement (Bases Placed)
open AliasFiles (Host)
open OwnerPath (Search)
open OwnerModel (Report)
open RelayFiles (File)
open LiveSpace (Site base lo hi)
open DataMemory (Apart)

local instance (a n p q : Nat) : Decidable (Apart a n p q) := by
  unfold Apart
  infer_instance

def role : Site → String
  | .app => "client"
  | .left => "left"
  | .right => "right"
  | .owner => "owner"
  | .extra => "extra"

def symbol : Request → String
  | .peer => "peer"
  | .slot => "slot"
  | .readA => "read_a"
  | .readB => "read_b"

def render (b : Bases) : Mark → String
  | .absent => "absent"
  | .check s t => "check " ++ role s ++ " " ++ role t
  | .reject s => "reject " ++ role s
  | .beginObject s => "begin " ++ role s
  | .bind q t => "bind " ++ symbol q ++ " " ++ role t
  | .missing q => "missing " ++ symbol q
  | .seal s => "seal " ++ role s ++ " " ++ toString (SealDomain.page b s) ++ " 4096"

def code : AliasModel.Event → Option Nat
  | .dependency | .missingPeer | .missingSlot => some 127
  | .version => some 1
  | .returned _ _ n => some n
  | _ => none

abbrev Calls := List (Nat × Nat)

def protections (b : Bases) (ev : List Mark) : Calls :=
  (ev.filterMap (lock b)).map fun a => (a,4096)

/-- Some loaders issue a final protection in an unobserved image.
Never discard a call whose range intersects a model reservation. -/
def outside (b : Bases) (a n : Nat) : Bool :=
  decide (a % 4096 = 0 ∧ n % 4096 = 0 ∧ 0 < n ∧ a+n ≤ 2^64) &&
  ([.app,.left,.right,.owner,.extra] : List Site).all fun s =>
    decide (Apart a n (base b s + lo s) (hi s - lo s))

theorem outside_iff {b : Bases} {a n : Nat} :
    outside b a n = true ↔
      (a % 4096 = 0 ∧ n % 4096 = 0 ∧ 0 < n ∧ a+n ≤ 2^64) ∧
        ∀ s, Apart a n (base b s + lo s) (hi s - lo s) := by
  rw [outside,Bool.and_eq_true,decide_eq_true_eq,List.all_eq_true]
  apply and_congr_right
  intro _
  constructor
  · intro h s
    exact of_decide_eq_true (h s (by cases s <;> decide))
  · intro h s _
    exact decide_eq_true (h s)

def extras (b : Bases) (e : AliasModel.Event) : Calls → Bool
  | [] => true
  | [(a,n)] => match e with
    | .returned .. => outside b a n
    | _ => false
  | _ => false

def agrees (b : Bases) (e : AliasModel.Event) (actual expected : Calls) :=
  actual.take expected.length == expected && extras b e (actual.drop expected.length)

theorem agrees_iff {b : Bases} {e : AliasModel.Event} {as cs : Calls} :
    agrees b e as cs = true ↔ ∃ tail, as = cs ++ tail ∧ extras b e tail = true := by
  simp only [agrees,Bool.and_eq_true,beq_iff_eq]
  constructor
  · rintro ⟨h,t⟩
    exact ⟨_,(List.take_append_drop cs.length as).symm.trans (by rw [h]),t⟩
  · rintro ⟨tail,rfl,ok⟩
    rw [List.take_left,List.drop_left]
    exact ⟨rfl,ok⟩

def verify (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat)
    (tokens : List String) (status : Nat) (calls : Calls) : Option Report := do
  if ¬ Placed b then none else
  let (ev,r) ← inspect h s pre b z PageModel.normal
  if ev.map (render b) == tokens && code r.event == some status &&
      agrees b r.event calls (protections b ev) then some r else none

theorem verify_iff {h : Host} {s : Search} {pre : Option File} {b : Bases} {z : Nat}
    {tokens : List String} {status : Nat} {calls : Calls} {r : Report} (v : PhaseCheck.Policy) :
    verify h s pre b z tokens status calls = some r ↔
      Placed b ∧ ∃ ev tail, Observed v h s pre b z PageModel.normal ev r ∧
        ev.map (render b) = tokens ∧ code r.event = some status ∧
        calls = protections b ev ++ tail ∧ extras b r.event tail = true := by
  by_cases place : Placed b
  · simp only [verify,place,not_true_eq_false,if_false,true_and]
    constructor
    · intro hit
      obtain ⟨⟨ev,u⟩,read,ok⟩ := Option.bind_eq_some.mp hit
      obtain ⟨pass,eq⟩ := Option.ite_none_right_eq_some.mp ok
      cases Option.some.inj eq
      simp only [Bool.and_eq_true,beq_iff_eq,agrees_iff] at pass
      obtain ⟨⟨labels,exit⟩,tail,calls,last⟩ := pass
      exact ⟨ev,tail,(projection place).mp read,labels,exit,calls,last⟩
    · rintro ⟨ev,tail,obs,rfl,status,eq,other⟩
      have same := agrees_iff.mpr ⟨tail,eq,other⟩
      simp only [(projection place).mpr obs,bind,Option.some_bind,status,same,
        beq_self_eq_true,Bool.and_self,if_true]
  · simp [verify,place]

end AbiLean.SealReceipt
