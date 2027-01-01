/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealRange
import AbiLean.SealLoop

/-! The selected images each have one effective GNU_RELRO page.
The domain is a statement about file selection, geometry and arithmetic
before version checking. Missing dependencies have no relocation phase. -/
namespace AbiLean.SealDomain
open PhaseData LiveSpace
open OwnerPlacement (Bases Placed)
open PhaseFiles (Selected)
open AliasFiles (Host)
open OwnerPath (Search)
open RelayFiles (File)

def page (b : Bases) (s : Site) := base b s + (lo s + 4096)

def Pages (x : Inputs) (b : Bases) : Prop :=
  ∀ s ∈ members x, SealRange.Layout (image x s) (base b s) (page b s) 4096

def Ready (b : Bases) : Option Inputs → Prop
  | none => True
  | some x => Pages x b

def Domain (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat) :=
  ∃ i, Selected h s pre b z i ∧ Ready b i

def check (b : Bases) : Option Inputs → Bool
  | none => true
  | some x => (members x).all fun s =>
    SealRange.inspect (image x s) (base b s) == some (page b s,4096)

def parse (h : Host) (s : Search) (pre : Option File) (b : Bases) (z : Nat) : Option (Option Inputs) :=
  (PhaseFiles.parse h s pre b z).filter (check b)

variable {x : Inputs} {b : Bases} {z : Nat} {i : Option Inputs}
  {h : Host} {s : Search} {pre : Option File}

theorem check_iff : check b i = true ↔ Ready b i := by
  cases i
  · simp [check,Ready]
  · simp [check,Ready,Pages,List.all_eq_true,SealRange.inspect_iff]

theorem parse_iff :
    parse h s pre b z = some i ↔ Selected h s pre b z i ∧ Ready b i := by
  simp [parse,PhaseFiles.parse_iff,check_iff]

theorem previous (dom : Domain h s pre b z) : PhaseScope.Domain h s pre b z :=
  let ⟨i,sel,_⟩ := dom
  ⟨i,sel⟩

theorem unique (dom : Domain h s pre b z) (sel : Selected h s pre b z i) : Ready b i := by
  obtain ⟨_,also,ok⟩ := dom
  cases Option.some.inj ((PhaseFiles.parse_iff.mpr also).symm.trans (PhaseFiles.parse_iff.mpr sel))
  exact ok

theorem domain_iff : Domain h s pre b z ↔ (parse h s pre b z).isSome = true := by
  simp only [Domain,Option.isSome_iff_exists,parse_iff]

end AbiLean.SealDomain
