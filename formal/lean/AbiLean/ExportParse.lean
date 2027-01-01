/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportTables
import AbiLean.DataImage

/-! The client uses the GNU executable profile with RX and RW loads.
An object-only GNU shared library has R and RW loads and no code. -/
namespace AbiLean.ExportParse
open GnuImage (Raw Image)
open ExportTables

def app (file : Raw) : Option (Image × Need) := do
  let i ← GnuImage.parse file true
  return (i,← need i)

def lib (file : Raw) : Option (Image × Offer) := do
  let i ← DataImage.parse file
  return (i,← offer i)

variable {file : Raw} {i : Image} {n : Need} {e : Offer}

theorem app_iff : app file = some (i,n) ↔ GnuImage.Profile file true i ∧ Imports i n := by
  simp only [app,bind,Option.bind_eq_some,pure,Option.some.injEq,Prod.mk.injEq,
    GnuImage.parse_iff,need_iff]
  exact ⟨fun ⟨_,p,_,q,rfl,rfl⟩ => ⟨p,q⟩,fun ⟨p,q⟩ => ⟨_,p,_,q,rfl,rfl⟩⟩

theorem lib_iff : lib file = some (i,e) ↔ DataImage.Profile file i ∧ Exports i e := by
  simp only [lib,bind,Option.bind_eq_some,pure,Option.some.injEq,Prod.mk.injEq,
    DataImage.parse_iff,offer_iff]
  exact ⟨fun ⟨_,p,_,q,rfl,rfl⟩ => ⟨p,q⟩,fun ⟨p,q⟩ => ⟨_,p,_,q,rfl,rfl⟩⟩

/-- Every imported GOT slot spans eight actual bytes of one writable
PT_LOAD. No claim about its initial contents is needed. -/
theorem slot (ok : app file = some (i,n)) :
    n.got % 8 = 0 ∧ ∃ s ∈ i.loads, GnuImage.Covers file s n.got 8 ∧ s.flags = 6 := by
  obtain ⟨p,imp⟩ := app_iff.mp ok
  exact ⟨imp.got.1,(GnuImage.writable_iff p _ _).mp imp.got.2⟩

end AbiLean.ExportParse
