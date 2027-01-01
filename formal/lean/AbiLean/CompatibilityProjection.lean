/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SysvAccessProjection
import AbiLean.SourceProjection

/-!
# Joint contract for one frozen unsigned load and a list of source reads

The ABI clause promises a stable value, also seen with the new reader.
The source clause promises acceptance and the same list of integers after
rebuilding. These are independent clients of a release. The six diagnoses
are local to this contract. They have no implied minimality.
-/
namespace AbiLean.CompatibilityProjection
open SysvProjection SysvBoundary SysvAccessProjection SourceProjection

inductive Reason where
  | frozenAccess
  | rebuild (why : Mechanism)
  deriving DecidableEq, Repr

def catalog : List Reason := .frozenAccess :: mechanisms.map Reason.rebuild

theorem six : catalog.length = 6 ∧ catalog.Nodup := by decide

/-- The ABI witness is a mismatch in representation on actual transitions
plus the change of displacement. The source witness names an old use,
its value and a declarative explanation in the new environment. -/
def Evidence (frozen rebuilt old new : Bytes) (l r : Path State)
    (base next : Env) (uses : List Use) : Reason → Prop
  | .frozenAccess =>
    ∃ d d', Encoding frozen d ∧ Encoding rebuilt d' ∧ d ≠ d' ∧
      ∃ pre q x y, Occurs view l pre q x ∧ Occurs view r pre q y ∧ x ≠ y ∧
        q.slot = .representation ∧ q.slot.operation = .access ∧
        FirstMismatch (provider old) (provider new) [] 1 (client d) q.slot
  | .rebuild why =>
    ∃ u ∈ uses, ∃ n, read base u = some n ∧ Explains next u n why

/-- No simulations, slot labels, diagnostics or precomputed compiler
verdicts are required as inputs. The executions use the small Step grammar.
The restored value is an explicit restriction to the offset experiment. -/
theorem break_iff_evidence {frozen rebuilt old new : Bytes} {l r freshPath : Path State}
    {expected observed : Nat} {base next : Env} {uses : List Use}
    (left : Ends leaf (.entry frozen old) l expected)
    (right : Ends leaf (.entry frozen new) r observed)
    (restored : Ends leaf (.entry rebuilt new) freshPath expected)
    (valid : ∀ u ∈ uses, read base u ≠ none) :
    (observed ≠ expected ∨ verdict base next uses ≠ .accepts) ↔
      ∃ why ∈ catalog, Evidence frozen rebuilt old new l r base next uses why := by
  obtain ⟨d,before,rfl⟩ := (execution_iff _ _ _ _).mp left
  obtain ⟨off,after,rfl⟩ := (execution_iff _ _ _ _).mp right
  obtain ⟨d',fresh,rfl⟩ := (execution_iff _ _ _ _).mp restored
  have h₁ := (checked _ _ _ _).mp before
  have h₂ := (checked _ _ _ _).mp after
  have h₃ := (checked _ _ _ _).mp fresh
  have fixed : ∀ i, Encoding frozen i → i = d := fun i enc =>
    Option.some.inj (((decode_iff _ _).mpr enc).symm.trans ((decode_iff _ _).mpr h₁.1))
  obtain rfl := fixed off h₂.1
  rw [break_iff_witness _ _ _ valid]
  constructor
  · rintro (different | ⟨u,mem,n,val,m,inside,reason⟩)
    · obtain ⟨moved,_,contacts⟩ := frozen_regression before after fresh different
      exact ⟨.frozenAccess,by simp [catalog],off,d',h₁.1,h₃.1,moved,contacts⟩
    · exact ⟨.rebuild m, by simp [catalog, inside], u,mem,n,val,reason⟩
  · rintro ⟨why,_,evidence⟩
    cases why with
    | frozenAccess =>
      obtain ⟨i,_,enc,_,_,_,q,_,_,_,_,_,_,_,first⟩ := evidence
      rw [fixed _ enc] at first
      left
      intro same
      have eq : provider old [] ⟨.representation,off⟩ =
          provider new [] ⟨.representation,off⟩ := by simp [provider,h₁.2,h₂.2,same]
      generalize q.slot = slot at first
      cases first with
      | here different => exact different eq
      | later _ rest => cases rest
    | rebuild m =>
      obtain ⟨u,mem,n,val,h⟩ := evidence
      exact .inr ⟨u,mem,n,val,m,mechanisms_complete _,h⟩

end AbiLean.CompatibilityProjection
