/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ElfImages
import AbiLean.ElfProjection

/-! Whole-file checks, using kernel reduction on the generated lists. -/
namespace AbiLean.ElfWitness
open ElfImages ElfProjection ElfCall SysvAccessProjection

set_option maxRecDepth 4096

def baseline : Reading :=
  ⟨0x400098,0x400090,2,[0x8b,7,0xc3],[7,0,0,0,11,0,0,0],0,7⟩
def replaced : Reading :=
  { baseline with record := [11,0,0,0,7,0,0,0], value := 11 }
def recompiled : Reading :=
  { replaced with width := 3, code := [0x8b,0x47,4,0xc3], off := 4, value := 7 }
def neighbor : Reading :=
  { baseline with record := [7,0,0,0,19,0,0,0] }
def larger : Reading :=
  { baseline with record := [7,1,0,0,11,0,0,0], value := 263 }

theorem old_read : inspect old = some baseline := by decide +kernel
theorem mixed_read : inspect mixed = some replaced := by decide +kernel
theorem rebuilt_read : inspect rebuilt = some recompiled := by decide +kernel
theorem control_read : inspect control = some neighbor := by decide +kernel
theorem wide_read : inspect wide = some larger := by decide +kernel

/-- Keep the consumer byte-for-byte unchanged while replacing the record.
Then preserve this record while replacing the reader. -/
theorem frozen : old.take 152 = mixed.take 152 ∧ mixed.drop 152 = rebuilt.drop 152 ∧
    old.take 144 = rebuilt.take 144 := by decide +kernel

/-- Linux reports identical low bytes for different 32-bit results.
No classification based only on that status can recover the stable tag. -/
theorem status_collision : baseline.value % 256 = larger.value % 256 ∧
    baseline.value = 7 ∧ larger.value ≠ 7 := by decide

/-- Out-of-profile cases must fail closed. None are passed to the OS. -/
theorem unsupported :
    inspect (old.take 159) = none ∧
    inspect (old.set 0 0) = none ∧       -- ELF magic
    inspect (old.set 18 3) = none ∧      -- machine
    inspect (old.set 24 160) = none ∧    -- entry one past segment
    inspect (old.set 56 2) = none ∧      -- multiple program headers
    inspect (old.set 68 4) = none ∧      -- no execute permission
    inspect (old.set 96 159) = none ∧    -- p_filesz
    inspect (old.set 104 161) = none ∧   -- p_memsz
    inspect (old.set 123 29) = none ∧    -- LEA leaves a short record
    inspect (old.set 128 28) = none ∧    -- CALL outside segment
    inspect (old.set 145 6) = none ∧     -- wrong base register
    inspect (old.set 146 0x90) = none ∧  -- missing RET
    inspect (old.set 135 61) = none ∧    -- wrong syscall number
    inspect (old.set 140 0) = none := by -- missing SYSCALL
  decide +kernel

/-- The kernel checks all inputs of the general theorem on the five files. -/
theorem end_to_end :
    Certificate old baseline ∧ Certificate mixed replaced ∧
    Certificate rebuilt recompiled ∧ Certificate control neighbor ∧ Certificate wide larger :=
  ⟨file_to_model old_read, file_to_model mixed_read, file_to_model rebuilt_read,
    file_to_model control_read, file_to_model wide_read⟩

theorem tag_regression :
    baseline.off ≠ recompiled.off ∧
    fires ⟨"tag",some 0,some 32⟩ = true ∧
    SysvBoundary.FirstMismatch (provider baseline.record) (provider replaced.record)
      [] 1 (client 0) .representation := by
  obtain ⟨moved,rule,contact⟩ :=
    file_regression old_read mixed_read rebuilt_read rfl rfl rfl (by decide)
  exact ⟨moved,rule "tag",contact⟩

end AbiLean.ElfWitness
