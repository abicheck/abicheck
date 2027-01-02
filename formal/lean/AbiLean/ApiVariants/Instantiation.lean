/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ApiVariants.Callable

namespace AbiLean.ApiVariants
namespace Instantiation
open AbiLean.ApiBasis (oldClient)

/-- Itanium §5.1, §5.2.6. The specialization name retains both arguments.
The member is static. Its definition is available only to the DSO. -/
def entry (s : String) (a : Ty) (i : Nat) :=
  ((s, a, i), contract [("x", a)] Ty.int false false)

/-- The installed declaration still names specialization zero, so the
rebuilt client must resolve the same import. The competing specialization
one has an identical call contract and a distinct external name. -/
def observe (s : String) (a : Ty) (ids : List Nat) : Outcome :=
  let need := entry s a 0
  let lib := ids.map (entry s a)
  { old := oldClient [need] lib
    rebuilt := if (ApiBasis.bind lib need.1).isSome then .accepts else .rejects }

theorem resolves (s : String) (a : Ty) (i : Nat) (ids : List Nat) :
    ApiBasis.bind (ids.map (entry s a)) (entry s a i).1 =
      if i ∈ ids then some (entry s a i).2 else none := by
  induction ids with
  | nil => simp [ApiBasis.bind]
  | cons n ns ih =>
    by_cases e : n = i
    · subst n
      simp [ApiBasis.bind,entry]
    · simp [ApiBasis.bind,entry,e,Ne.symm e] at ih ⊢
      exact ih

theorem presence (s : String) (a : Ty) (ids : List Nat) :
    ((observe s a ids).old = .keeps ↔ 0 ∈ ids) ∧
    ((observe s a ids).rebuilt = .accepts ↔ 0 ∈ ids) := by
  unfold observe
  simp only [oldClient, List.all_cons, ApiBasis.serves, resolves]
  by_cases h : 0 ∈ ids <;> simp [h]

end Instantiation

def Case.instantiation (c : Case) (a : Ty) : Option Outcome :=
  if c.cLinkage then none else
  match c.edit with
  | "instantiation_added" => some (Instantiation.observe c.context a [0,1])
  | "instantiation_dropped" => some (Instantiation.observe c.context a [1])
  | _ => none

end AbiLean.ApiVariants
