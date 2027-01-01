/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ElfLoad
import AbiLean.ElfCall
import AbiLean.ElfReader

/-!
# Complete file to a returned value

The executable checker takes a byte list. It has no external parameters for
entry, callee, layout, offset, value or status. Rejection means unsupported.
-/
namespace AbiLean.ElfProjection
open ElfLoad ElfCall SysvAccessProjection

def inspect (file : Bytes) : Option Reading :=
  (load file).bind fun img => recognize (window img) img.entry

theorem inspect_iff (file : Bytes) (r : Reading) :
    inspect file = some r ↔ ∃ img, img.bytes = file ∧ Header file img.base img.entry ∧
      Local (window img) img.entry r := by
  unfold inspect
  rw [Option.bind_eq_some]
  simp only [recognize_iff, load_iff, and_assoc]

/-- Exact four bytes at the effective address. This proof only relates
the two ways of slicing the buffer and does not depend on the decoder. -/
private theorem take_load (bs : Bytes) (d : Nat) :
    load32 ((bs.drop d).take 4) 0 = load32 bs d := by
  unfold load32
  rw [List.drop_zero]
  generalize bs.drop d = xs
  cases xs with
  | nil => rfl
  | cons _ xs =>
    cases xs with
    | nil => rfl
    | cons _ xs =>
      cases xs with
      | nil => rfl
      | cons _ xs => cases xs <;> rfl

theorem mapped_read {img : Image} {r : Reading} (ok : Local (window img) img.entry r) :
    load32 r.record r.off = some r.value := by
  obtain ⟨_,_,_,value,_,_,_,_,_,record,_,fit⟩ := ok
  unfold ElfCall.word at value
  rw [subwindow record r.off 4 fit] at value
  rw [← take_load]
  exact value

/-- Stack addresses are abstracted to a single slot. The separation
condition keeps it above the complete mapped page, including its padding.
Physical permission to write the slot is a platform premise. -/
def Stack (img : Image) (sp : Nat) : Prop :=
  sp % 16 = 0 ∧ img.base + 4096 + 8 ≤ sp ∧ sp < 2^47

theorem stack_discipline {img : Image} {sp : Nat} (valid : Stack img sp)
    (r : Reading) (ax : Nat) :
    let called := Regs.mk r.target r.ptr ax (some (img.entry+12))
    let returned := Regs.mk (img.entry+12) r.ptr r.value none
    rsp sp called + 8 = sp ∧ rsp sp called % 16 = 8 ∧
      img.base + 4096 ≤ rsp sp called ∧ rsp sp returned = sp := by
  obtain ⟨_,_,_⟩ := valid
  simp [rsp]
  omega


/-- No leaf verdict is used by inspect. The contiguous instruction bytes
follow from the per-instruction fetches, and the field value follows from
the subwindow at RDI plus the decoded displacement. -/
theorem agrees {img : Image} {r : Reading} (ok : Local (window img) img.entry r) :
    checkRead r.code r.record r.off r.value = true := by
  have data := mapped_read ok
  obtain ⟨_,_,mov,_,ret,_,_,_,code,_⟩ := ok
  exact (checked _ _ _ _).mpr ⟨ElfReader.encoding mov ret code,data⟩

/-- All endpoints for one file. The only input evidence is acceptance of
the full byte list. In particular no equality of execution results,
load addresses, precomputed field location or witness trace is required. -/
structure Certificate (file : Bytes) (r : Reading) : Prop where
  machine : ∃ img, load file = some img ∧ Header file img.base img.entry ∧
    Execution (window img) img.entry r ∧
    r.code = (file.drop (r.target-img.base)).take (r.width+1) ∧
    r.record = (file.drop (r.ptr-img.base)).take 8
  read : checkRead r.code r.record r.off r.value = true
  path : SysvProjection.Ends leaf (.entry r.code r.record)
    (trace r.code r.record r.off r.value) r.value
  result : SysvBoundary.run (provider r.record) [] 1 (client r.off) = some r.value

theorem file_to_model {file : Bytes} {r : Reading} (accepted : inspect file = some r) :
    Certificate file r := by
  obtain ⟨img,idFile,header,localFacts⟩ := (inspect_iff file r).mp accepted
  have ok := agrees localFacts
  obtain ⟨init,path,_⟩ := certified ok
  have model := SysvProjection.project (simulation r.record) init path
  refine ⟨?_,ok,path,SysvProjection.reproduced model (Nat.le_refl 1)⟩
  refine ⟨img,(load_iff _ _).mpr ⟨idFile,header⟩,header,execute localFacts,?_⟩
  obtain ⟨_,_,_,_,_,_,_,_,code,data,_⟩ := localFacts
  rw [← idFile]
  exact ⟨((window_iff _ _ _ _).mp code).2.2, ((window_iff _ _ _ _).mp data).2.2⟩

/-- A frozen reader and a restored value under recompilation determine
a field displacement change and a specific mismatch of the ABI model.
Binding the read to a source-level field name remains external. -/
theorem file_regression {old mixed rebuilt : Bytes} {a b c : Reading}
    (first : inspect old = some a) (second : inspect mixed = some b)
    (fresh : inspect rebuilt = some c)
    (frozen : a.code = b.code) (same : b.record = c.record)
    (restored : c.value = a.value) (broken : b.value ≠ a.value) :
    a.off ≠ c.off ∧
    (∀ field, fires ⟨field,some (8*a.off),some (8*c.off)⟩ = true) ∧
    SysvBoundary.FirstMismatch (provider a.record) (provider b.record) []
      1 (client a.off) .representation := by
  have before := (file_to_model first).read
  have after := (file_to_model second).read
  have again := (file_to_model fresh).read
  have offset : b.off = a.off := by
    have dec := (decode_iff _ _).mpr ((checked _ _ _ _).mp after).1
    rw [← frozen] at dec
    exact Option.some.inj (dec.symm.trans ((decode_iff _ _).mpr ((checked _ _ _ _).mp before).1))
  rw [← frozen, offset] at after
  rw [← same, restored] at again
  obtain ⟨ne,rule,_,q,_,_,_,_,_,slot,_,mismatch⟩ := frozen_regression before after again broken
  exact ⟨ne,rule,slot ▸ mismatch⟩

end AbiLean.ElfProjection
