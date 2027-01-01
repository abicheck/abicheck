/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageImage
import AbiLean.DataTables

/-!
# Pointer relocation with a possibly unaligned or zero-filled pointee

The relocation writes a full aligned, initialized eight-byte slot. The
selected four bytes need only be mapped and disjoint from that slot.
The same ELF metadata rules apply to both kinds of provider.
-/
namespace AbiLean.PageTables
open GnuImage (Raw Image read writable)
open PageImage (Writable byte)
open NeededBinding (Definition)
open DataTables (Owner ProviderFor ownerDataFor ownerFor_iff)
open GnuTables (tag)
open ElfLoad (word)

abbrev DataBounds (i : Image) (s : Definition) (addend : Nat) : Prop :=
  s.size = 8 ∧ 8192 ≤ s.value ∧ s.value + 8 ≤ 12288 ∧ s.value % 8 = 0 ∧
  writable i s.value 8 = true ∧ 8192 ≤ addend ∧ addend + 4 ≤ 16384 ∧
  Writable i addend 4 ∧ (s.value + 8 ≤ addend ∨ addend + 4 ≤ s.value)

abbrev OwnerRules (i : Image) := DataTables.OwnerRulesFor (DataBounds i) i
def ownerData (i : Image) := ownerDataFor (DataBounds i) i
def Provider (i : Image) (p : Owner) := ProviderFor (DataBounds i) i p

theorem owner_iff (i : Image) (p : Owner) : ownerData i = some p ↔ Provider i p :=
  ownerFor_iff (DataBounds i) i p

variable {file : Raw} {i : Image} {p : Owner} {s : Definition}

theorem Provider.single (valid : Provider i p) :
    ∃ s, p.lib.symbols = [s] ∧ p.lib.versions = [s.key.version] ∧
      p.lib.needed = [] ∧ s.size = 8 := by
  obtain ⟨s,syms,versions,deps,bounds⟩ := ProviderFor.single valid
  exact ⟨s,syms,versions,deps,bounds.1⟩

theorem Provider.bounds (valid : Provider i p) (mem : s ∈ p.lib.symbols) :
    DataBounds i s p.addend :=
  ProviderFor.bounds valid mem

theorem Provider.relative (valid : Provider i p) (mem : s ∈ p.lib.symbols) :
    ∃ rel, read i (tag i 7) 24 = some rel ∧ word rel 0 8 = s.value ∧
      word rel 8 8 = 8 ∧ word rel 16 8 = p.addend ∧ p.addend < 2^63 :=
  ProviderFor.relative valid mem

theorem Provider.total (valid : Provider i p) (ok : PageImage.Profile file i) :
    ∀ k < 4, byte i (p.addend+k) ≠ none := by
  obtain ⟨_,_,_,_,⟨_,_,_,_,_,_,_,mapped,_⟩⟩ := ProviderFor.single valid
  exact ok.mapped mapped

theorem of_data (ok : DataImage.Profile file i) (valid : DataTables.Provider i p) :
    Provider i p := by
  obtain ⟨t,rel,slices,hit,checks,eq⟩ := valid
  obtain ⟨tags,common,count,deps,hash,symbols,slot,kind,positive,
    size,lo,hi,align,wr,start,stop,_,inside,apart⟩ := checks
  exact ⟨t,rel,slices,hit,⟨tags,common,count,deps,hash,symbols,slot,kind,positive,
    size,lo,hi,align,wr,start,by omega,(PageImage.of_data ok).writable inside,apart⟩,eq⟩

end AbiLean.PageTables
