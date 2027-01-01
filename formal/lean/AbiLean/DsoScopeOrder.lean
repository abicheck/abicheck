/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeExamples
import AbiLean.DsoScopeSingleton
import AbiLean.DsoAlternatives
import AbiLean.DsoScopeAgreement

/-!
# No fixed directory probe limit decides this contract

For every k the same real client has two supported scopes with identical
first k entries. Both bind, but only one preserves the promised EAX.
An unbounded witness location is compatible with a finite set of causes.
-/
namespace AbiLean.DsoScopeOrder
open DsoLoad DsoTables DsoCall DsoScope DsoImages DsoWitness DsoScopeExamples

/-- Same dependency, same two earlier files, opposite global order.
The witness includes both successful bindings and the changed result at
one and the same abstract request. -/
theorem reorder :
    let first : Scope := ⟨[(soname,missing)],[aux old,alt changed]⟩
    let second : Scope := ⟨[(soname,missing)],[alt changed,aux old]⟩
    Keeps client first 7 ∧ ¬ Keeps client second 7 ∧
    Witness client second 7 .result ∧
    SysvBoundary.FirstMismatch (DsoProjection.implementation before.leaf.code)
      (DsoProjection.implementation after.leaf.code) [] 1
      (DsoProjection.application before.leaf.record) .result := by
  have diff : before.leaf.value ≠ after.leaf.value := by decide
  have mismatch := mismatch_iff auxFirst altFirst
  exact ⟨(keeps_iff auxFirst).mpr ⟨_,rfl⟩,mismatch.1.mpr diff,
    (witness_iff altFirst).mpr (by decide),mismatch.2.mp diff⟩

def delayed (k : Nat) (lib : Bytes) : Scope :=
  ⟨List.replicate k decoy ++ [(soname,lib)],[]⟩

private theorem skip {n : Need} (ne : ¬ fileMatch n decoy) (k : Nat) (rest : List Entry) :
    pick (fileMatch n) (List.replicate k decoy ++ rest) = pick (fileMatch n) rest := by
  induction k with
  | zero => rfl
  | succ k ih => rw [List.replicate_succ,List.cons_append,pick,if_neg ne,ih]

theorem delay (k : Nat) (lib : Bytes) :
    inspect client (delayed k lib) = (DsoProjection.inspect client soname lib).map (annotate lib) := by
  obtain ⟨c,d,n,e,h⟩ := (DsoProjection.returned_iff _ _ _ _ _).mp original
  have req := (DsoProjection.request_iff _ _ _).mpr
    ⟨h.executable,h.imported,h.location.symm ▸ h.initial⟩
  have ne : ¬ fileMatch n decoy := by
    rw [fileMatch,h.selected]
    decide
  rw [← inspect_singleton]
  simp [inspect,link,req,globals,load,delayed,skip ne]

theorem left (k : Nat) :
    inspect client (delayed k old) = some (.returned old slot before) := by
  rw [delay,original]
  rfl

theorem right (k : Nat) :
    inspect client (delayed k changed) = some (.returned changed slot after) := by
  rw [delay,replacement]
  rfl

theorem same_prefix (k : Nat) :
    (delayed k old).entries.take k = (delayed k changed).entries.take k := by
  simp only [delayed]
  rw [List.take_append_of_le_length (by simp),List.take_append_of_le_length (by simp)]

private theorem binds {s : Scope} {raw : Bytes} {o : Observation}
    (h : inspect client s = some (.returned raw slot o)) : Bindable client s := by
  obtain ⟨c,n,w,binding,_⟩ := returned_iff.mp h
  exact ⟨c,n,w,binding⟩

theorem unbounded (k : Nat) :
    Supported client (delayed k old) ∧ Supported client (delayed k changed) ∧
    Bindable client (delayed k old) ∧ Bindable client (delayed k changed) ∧
    Keeps client (delayed k old) 7 ∧ ¬ Keeps client (delayed k changed) 7 ∧
    Witness client (delayed k changed) 7 .result := by
  have bad : Witness client (delayed k changed) 7 .result :=
    (witness_iff (right k)).mpr (by decide)
  exact ⟨all_inputs.2.mpr ⟨_,left k⟩,all_inputs.2.mpr ⟨_,right k⟩,
    binds (left k),binds (right k),(keeps_iff (left k)).mpr ⟨old,rfl⟩,witness_excludes bad,bad⟩

/-- Even knowing the list length and the global prefix does not make a
fixed probe bound sufficient. The predicate may depend on the fixed app. -/
theorem no_cutoff (k : Nat) (predict : List Entry → Nat → List Bytes → Prop) :
    ¬ ∀ s, Supported client s →
      (predict (s.entries.take k) s.entries.length s.earlier ↔ Keeps client s 7) := by
  intro exactOn
  obtain ⟨l,r,_,_,ok,bad,_⟩ := unbounded k
  have yes := (exactOn _ l).mpr ok
  rw [same_prefix] at yes
  apply bad
  apply (exactOn _ r).mp
  simpa [delayed] using yes

/-- Restricting a choice between two return values to one of them is
permitted. Adding a new value breaks the old single-value promise. -/
theorem directional (k : Nat) :
    Preserves client (· ∈ [delayed k old, delayed k changed]) (· ∈ [delayed k changed]) ∧
    ¬ Preserves client (· ∈ [delayed k old]) (· ∈ [delayed k old, delayed k changed]) := by
  have narrow : batch client [delayed k old, delayed k changed] [delayed k changed] =
      some true := by
    simp [batch,evaluate,left,right,event,accepted,hasValue,before,after]
  have widen : batch client [delayed k old] [delayed k old, delayed k changed] =
      some false := by
    simp [batch,evaluate,left,right,event,accepted,hasValue,before,after]
  exact ⟨(batch_correct narrow).mp rfl,fun h => Bool.false_ne_true ((batch_correct widen).mpr h)⟩

end AbiLean.DsoScopeOrder
