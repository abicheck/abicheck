/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeDomain

/-!
# Agreement with a single frozen application

The winning file can differ from the mandatory dependency. The consumer's
request still contains the same record and no field displacement.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoCall
open DsoProjection (application implementation words)

variable {app p q : Bytes} {s t : Scope} {i j : Nat} {a b : Observation}

private theorem answer (ok : inspect app s = some (.returned p i a)) :
    implementation a.leaf.code [] ⟨.result,a.leaf.record⟩ = some a.leaf.value := by
  obtain ⟨_,_,_,_,_,_,_,_,_,read,_⟩ := files_to_execution ok
  obtain ⟨encoding,value⟩ := (SysvAccessProjection.checked _ _ _ _).mp read
  simp [implementation,(SysvAccessProjection.decode_iff _ _).mpr encoding,value]

theorem frozen_client (old : inspect app s = some (.returned p i a))
    (new : inspect app t = some (.returned q j b)) :
    i = j ∧ a.plt = b.plt ∧ a.leaf.ptr = b.leaf.ptr ∧ a.leaf.record = b.leaf.record ∧
    (a.leaf.value ≠ b.leaf.value → a.leaf.off ≠ b.leaf.off) := by
  obtain ⟨c,n,w,x,_,rfl,shape⟩ := returned_iff.mp old
  obtain ⟨d,m,z,y,_,rfl,shape'⟩ := returned_iff.mp new
  have r := request_spec.mpr x.source.1
  have r' := request_spec.mpr y.source.1
  cases Option.some.inj (r.symm.trans r')
  obtain ⟨lea,call,_,_,_,v,_,_,_,_,_,data,_⟩ := shape
  obtain ⟨lea',call',_,_,_,v',_,_,_,_,_,data',_⟩ := shape'
  have ptr := ElfCall.Inst.lea.inj (Option.some.inj (lea.symm.trans lea'))
  have plt := ElfCall.Inst.call.inj (Option.some.inj (call.symm.trans call'))
  rw [ptr] at data v
  refine ⟨rfl,plt,ptr,Option.some.inj (data.symm.trans data'),?_⟩
  intro diff same
  rw [same] at v
  exact diff (Option.some.inj (v.symm.trans v'))

/-- A changed result, a lost contract and the abstract boundary mismatch
are equivalent. Equality of the providers' identities is not required. -/
theorem mismatch_iff (old : inspect app s = some (.returned p i a))
    (new : inspect app t = some (.returned q j b)) :
    (¬ Keeps app t a.leaf.value ↔ a.leaf.value ≠ b.leaf.value) ∧
    (a.leaf.value ≠ b.leaf.value ↔
      SysvBoundary.FirstMismatch (implementation a.leaf.code) (implementation b.leaf.code)
        [] 1 (application a.leaf.record) .result) := by
  have same := (frozen_client old new).2.2.2.1
  have response := answer new
  rw [← same] at response
  have compare : implementation a.leaf.code [] ⟨.result,a.leaf.record⟩ ≠
        implementation b.leaf.code [] ⟨.result,a.leaf.record⟩ ↔ a.leaf.value ≠ b.leaf.value := by
    rw [answer old,response]
    simp
  constructor
  · simp [keeps_iff new,event,eq_comm]
  · constructor
    · exact fun ne => .here (compare.mpr ne)
    · intro mismatch
      cases mismatch with
      | here ne => exact compare.mp ne
      | later _ rest => cases rest

/-- On valid inputs the machine either rejects at lookup or reaches
the exit state after eight steps. There is no unbounded retry or loop.
Outside this grammar a failed decode is not evidence of divergence. -/
theorem terminates (supported : Supported app s) {bias : Nat} (hb : Bias bias) (di ax : Nat) :
    (∃ k ∈ linkSlots, Rejection app s k) ∨
    ∃ c n w status, Resolution app s (.bound c n w) ∧
      run (ElfLoad.window c.rx) (ElfLoad.window w.image.rx)
        (relocate (words c) n.got bias w.sym.value) bias 8 (.live ⟨c.rx.entry,di,ax,none⟩) =
      some (.exited status) := by
  obtain ⟨r,res,can⟩ := supported_iff.mp supported
  cases r with
  | absent => exact .inl ⟨.dependency,by decide,.dependency res⟩
  | version => exact .inl ⟨.versionAdmission,by decide,.version res⟩
  | symbol => exact .inl ⟨.name,by decide,.symbol res⟩
  | bound c n w =>
    obtain ⟨o,shape⟩ := can
    exact .inr ⟨c,n,w,_,res,(execute shape hb (words c)).exited di ax⟩

end AbiLean.DsoScope
