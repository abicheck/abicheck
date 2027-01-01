/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.TimedRefresh

/-!
# An exact cause for a changed scheduled table read

The cutoff is per virtual page. A later file change may be visible
through another alias. Restored values and writes beyond the cutoff
cannot account for failure at this address.
-/
namespace AbiLean.TimedBreak
open TimedPage (Event before files)
open TimedMemory (Target Edits events backing)
open TimedRefresh (byteOK check stable)
open PhaseData (Inputs image body)
open PhaseFrame (updates)
open LiveSpace (base)
open LifetimeVM (Files)
open LifetimeWindows (seed)
open OwnerPlacement (Bases)
open DiscoverFootprint (offset)
open PhaseSchedule (Visit)
open LiveInstall (Order)
open LiveSlices (Window)
open DataPlan (Patch)

def Changed (m : Files UInt8) (k off : Nat) (xs : List Event) :=
  ∃ pre value post, xs = pre ++ Event.file k off value :: post ∧ value ≠ m k off ∧
    ∀ b, Event.file k off b ∉ post

variable {k off a : Nat} {xs : List Event} {x : Inputs} {b : Bases} {z : Nat}
  {d : Target} {edits : Edits} {v : Visit} {o : Order} {front : List Patch}

private theorem last (k off : Nat) (xs : List Event) :
    (∀ b, Event.file k off b ∉ xs) ∨
    ∃ pre value post, xs = pre ++ Event.file k off value :: post ∧
      ∀ b, Event.file k off b ∉ post := by
  induction xs with
  | nil => exact .inl (by simp)
  | cons head tail ih =>
    rcases ih with quiet | ⟨pre,x,post,rfl,endAt⟩
    · by_cases used : ∃ v, head = .file k off v
      · obtain ⟨v,rfl⟩ := used
        exact .inr ⟨[],v,tail,rfl,quiet⟩
      · left
        intro v h
        exact (List.mem_cons.mp h).elim (fun eq => used ⟨v,eq.symm⟩) (quiet v)
    · exact .inr ⟨head :: pre,x,post,rfl,endAt⟩

theorem changed_iff (m : Files UInt8) :
    files m xs k off ≠ m k off ↔ Changed m k off xs := by
  constructor
  · intro bad
    rcases last k off xs with quiet | ⟨pre,x,post,rfl,none⟩
    · exact (bad (TimedPage.files_unchanged _ quiet)).elim
    · rw [TimedPage.files_last _ _ _ none] at bad
      exact ⟨_,_,_,rfl,bad,none⟩
  · rintro ⟨pre,x,post,rfl,ne,none⟩
    rwa [TimedPage.files_last _ _ _ none]

def Hit (x : Inputs) (b : Bases) (z : Nat) (d : Target) (edits : Edits)
    (front : List Patch) (a : Nat) :=
  Changed (seed d.key (image x d.site).raw).files d.key (offset (a-base b d.site))
    (before a (events d (updates x b z) edits front))

theorem byte_iff : byteOK x b z d edits front a = false ↔ Hit x b z d edits front a := by
  simp only [byteOK,backing,Hit,← changed_iff,beq_eq_false_iff_ne]

def Difference (o : Order) (v : Visit) (x : Inputs) (b : Bases) (z : Nat)
    (d : Target) (edits : Edits) :=
  let ps := (SealLoop.result o x b z).reloc.writes
  ∃ n ≤ ps.length, v n d.site = true ∧ ∃ w ∈ body x d.site, ∃ j < w.size,
    Hit x b z d edits (ps.take n) (base b d.site+w.start+j)

theorem difference_iff :
    stable o v x b z d edits = false ↔ Difference o v x b z d edits := by
  simp only [stable,Difference,List.all_eq_false,List.mem_range,Nat.lt_succ_iff]
  apply exists_congr
  intro n
  apply and_congr_right
  intro _
  unfold check
  cases h : v n d.site <;> simp [List.all_eq_false,byte_iff]

end AbiLean.TimedBreak
