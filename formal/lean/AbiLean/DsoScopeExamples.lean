/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScope
import AbiLean.DsoWitness

/-! Kernel checks on the same full files as the Linux scope experiment.
Only the three SONAME letters differ in the extra global objects. -/
namespace AbiLean.DsoScopeExamples
open DsoLoad DsoScope DsoImages DsoWitness

def alt (raw : Bytes) := ((raw.set 252 97).set 253 108).set 254 116
def aux (raw : Bytes) := ((raw.set 252 97).set 253 117).set 254 120
def decoy : Entry := ("libalt.so.1".toUTF8.data.toList,alt changed)

def probe (files : List Bytes) (earlier : List Bytes) :=
  inspect client ⟨files.map (soname,·),earlier⟩

set_option maxRecDepth 16384
set_option maxHeartbeats 6000000

theorem searchOld : probe [old,changed] [] = some (.returned old slot before) := by
  decide +kernel

theorem searchChanged : probe [changed,old] [] = some (.returned changed slot after) := by
  decide +kernel

theorem skipDecoy :
    inspect client ⟨[decoy,(soname,old)],[]⟩ = some (.returned old slot before) := by
  decide +kernel

theorem noVersionFallback : probe [wrongVersion,old] [] = some .version := by decide +kernel
theorem noSymbolFallback : probe [missing,old] [] = some .symbol := by decide +kernel

theorem preempt : probe [old] [alt changed] = some (.returned (alt changed) slot after) := by
  decide +kernel

theorem admissionFirst : probe [wrongVersion] [alt changed] = some .version := by
  decide +kernel

theorem rescue : probe [missing] [alt changed] = some (.returned (alt changed) slot after) := by
  decide +kernel

theorem skipVersion :
    probe [changed] [alt wrongVersion] = some (.returned changed slot after) := by
  decide +kernel

theorem skipName : probe [changed] [alt missing] = some (.returned changed slot after) := by
  decide +kernel

theorem altFirst :
    probe [missing] [alt changed,aux old] = some (.returned (alt changed) slot after) := by
  decide +kernel

theorem auxFirst :
    probe [missing] [aux old,alt changed] = some (.returned (aux old) slot before) := by
  decide +kernel

theorem skipBoth :
    probe [changed] [alt wrongVersion,aux missing] = some (.returned changed slot after) := by
  decide +kernel

/-- No dependency, no reuse profile, and no silent fallback after an
unsupported first candidate. A later unexamined file need not parse. -/
theorem boundaries :
    probe [] [alt changed] = some .absent ∧
    probe [old] [changed] = none ∧ probe [[],old] [] = none ∧
    probe [old,[]] [] = some (.returned old slot before) := by
  decide +kernel

end AbiLean.DsoScopeExamples
