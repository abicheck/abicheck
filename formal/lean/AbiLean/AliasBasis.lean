/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasReach
import AbiLean.AliasViews

/-!
# Sufficient raw seeds for every address-free view

The four second-call fault positions need a freely selectable first
return. Agreement on shared bytes permits this even when only one
byte of the second operand lies on the denied page.
-/
namespace AbiLean.AliasBasis
open AliasModel AliasReach AliasViews
open AliasFiles (Host)
open PageModel (normal modes)
open RelayFiles (File)

def Seeds (h : Host) := ∀ i ≤ 4, Seed h 12284 (12284+i)

variable {h : Host} {p q x y : Nat} {e : Event} {c : Option File}

theorem normal_of_row {es : List Event}
    (row : modes.map (inspect h c) = (e :: es).map some) :
    Seen h c normal e := by
  simp only [modes,List.map_cons,List.cons.injEq] at row
  exact inspect_iff.mp row.1

theorem from_table {cases : List (Option File)} {rows : List (List Event)}
    (table : cases.map (fun c => modes.map (inspect h c)) = rows.map (List.map some))
    (mem : e ∈ rows.flatten) : Attained h e := by
  obtain ⟨row,hit,inside⟩ := List.mem_flatten.mp mem
  have matrix := List.mem_map_of_mem (List.map (@some Event)) hit
  rw [← table] at matrix
  obtain ⟨c,_,eq⟩ := List.mem_map.mp matrix
  have seen := List.mem_map_of_mem some inside
  rw [← eq] at seen
  obtain ⟨m,_,valid⟩ := List.mem_map.mp seen
  exact ⟨c,m,inspect_iff.mp valid⟩

theorem all_pairs (seeds : Seeds h) (a : x < 2^32) (b : y < 2^32) :
    Attained h (success x y) := by
  have seed := seeds 4 (by decide)
  obtain ⟨_,_,run⟩ := (independent seed (by left; decide)).mpr ⟨a,b⟩
  obtain ⟨_,placed⟩ := PagePlacement.possible
  exact ⟨_,_,((AliasExecution.runs_iff placed).mp (run _ placed)).1⟩

theorem all_second (seeds : Seeds h) (a : x < 2^32) (k : Nat) (lt : k < 4)
    (r : PageRead.Denial) : Attained h (.second x 10 12288 k r) := by
  have seed := seeds (4-k) (by omega)
  obtain ⟨c,seen⟩ := seed.fault (by omega) a r
  rw [show 12288 - (12284+(4-k)) = k by omega,
      show 12284+(4-k)+k = 12288 by omega] at seen
  exact ⟨c,_,seen⟩

theorem onto (seeds : Seeds h) (initial : ∀ j < 14, ∃ e, Attained h e ∧ code e = j) :
    Onto h := by
  intro j lt
  by_cases small : j < 14
  · exact initial j small
  by_cases partialRun : j < 14 + 8*2^32
  · let x := (j-14)/8
    let k := (j-14)%8/2
    have fit : x < 2^32 := by unfold x; omega
    have bound : k < 4 := by unfold k; omega
    by_cases even : j%2 = 0
    · refine ⟨_,all_second seeds fit k bound .protectedPage,?_⟩
      simp [code,reason,x,k]; omega
    · refine ⟨_,all_second seeds fit k bound .unmapped,?_⟩
      simp [code,reason,x,k]; omega
  · let n := j-(14 + 8*2^32)
    have first : n / 2^32 < 2^32 := by unfold n; unfold limit at lt; omega
    have second : n % 2^32 < 2^32 := Nat.mod_lt _ (by decide)
    refine ⟨_,all_pairs seeds first second,?_⟩
    simp [code,success,n]; omega

end AbiLean.AliasBasis
