/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoCertificate
import AbiLean.DsoImages

/-! Kernel reductions on the actual client and five entire shared objects. -/
namespace AbiLean.DsoWitness
open DsoProjection DsoCall DsoImages

set_option maxRecDepth 8192
set_option maxHeartbeats 2000000

def soname := "libtag.so.1".toUTF8.data.toList
def slot := 0x401348
def before : Observation :=
  ⟨0x400190,0x400198,232,2,[0x8b,7,0xc3],[7,0,0,0,11,0,0,0],0,7⟩
def after : Observation :=
  ⟨0x400190,0x400198,232,3,[0x8b,0x47,4,0xc3],before.leaf.record,4,11⟩
def relocated : Observation :=
  {before with leaf := {before.leaf with target := 240}}

theorem original : inspect client soname old = some (.returned slot before) := by decide +kernel
theorem replacement : inspect client soname changed = some (.returned slot after) := by decide +kernel
theorem moved_address : inspect client soname moved = some (.returned slot relocated) := by decide +kernel
theorem no_version : inspect client soname wrongVersion = some .version := by decide +kernel
theorem no_symbol : inspect client soname missing = some .symbol := by decide +kernel
theorem no_library : inspect client [] old = some .absent := by decide +kernel

/-- Local version numbers may differ across objects. Renumbering the
definition and its symbol together keeps the result, unlike a stale index. -/
theorem renumbered :
    inspect client soname ((old.set 350 5).set 356 5) = some (.returned slot before) := by
  decide +kernel

/-- Corruptions of the interpreter, flags, relocation, version data, jump
or callee. None are executed on the host. Unsupported is distinct from
a known missing version or symbol. -/
theorem unsupported :
    inspect (client.set 344 0) soname old = none ∧
    inspect (client.set 792 0) soname old = none ∧   -- clear DF_BIND_NOW
    inspect (client.set 560 6) soname old = none ∧   -- wrong relocation kind
    inspect (client.set 564 2) soname old = none ∧   -- wrong symbol index
    inspect (client.set 568 1) soname old = none ∧   -- nonzero addend
    inspect (client.set 840 1) soname old = none ∧   -- nonempty initial slot
    inspect (client.set 402 0) soname old = none ∧   -- PLT addresses a different word
    inspect client soname (old.set 350 5) = none ∧   -- stale versym
    inspect client soname (old.set 360 0) = none ∧   -- wrong version hash
    inspect client soname (old.set 234 0) = none := by  -- no RET
  decide +kernel


/-- For any admissible load bias the client reaches the callee through the
updated GOT word, pops the saved PC and returns the specified value. -/
def Runs (file : List UInt8) (o : Observation) : Prop :=
  ∃ c d n e, Bound client soname file slot o c d n e ∧
    ∀ bias, Bias bias →
      let got := relocate (words c) slot bias e.value
      got slot = some (bias + o.leaf.target) ∧
      Execution c.rx d.rx got bias o

theorem runs {file : List UInt8} {o : Observation}
    (ok : inspect client soname file = some (.returned slot o)) : Runs file o := by
  obtain ⟨⟨c,d,n,e,h,exec⟩,_⟩ := files_to_model ok
  exact ⟨c,d,n,e,h,fun bias addr => ⟨(exec bias addr).1,(exec bias addr).2.2⟩⟩

theorem end_to_end : Runs old before ∧ Runs changed after ∧ Runs moved relocated :=
  ⟨runs original,runs replacement,runs moved_address⟩

theorem result_changed :
    before.leaf.record = after.leaf.record ∧ before.leaf.off ≠ after.leaf.off ∧
    SysvBoundary.FirstMismatch (implementation before.leaf.code) (implementation after.leaf.code)
      [] 1 (application before.leaf.record) .result := by
  have diff : before.leaf.value ≠ after.leaf.value := by decide
  obtain ⟨_,_,_,same,off⟩ := frozen_client original replacement
  exact ⟨same,off diff,(replacement_iff original replacement).mp diff⟩

theorem moved_only :
    before.leaf.target ≠ relocated.leaf.target ∧
    ¬ SysvBoundary.FirstMismatch (implementation before.leaf.code)
      (implementation relocated.leaf.code) [] 1 (application before.leaf.record) .result :=
  ⟨by decide,fun h => (replacement_iff original moved_address).mpr h rfl⟩

end AbiLean.DsoWitness
