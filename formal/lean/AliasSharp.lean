/- SPDX-License-Identifier: Apache-2.0 -/
import AliasRealized
import AliasEdges

/-! Sharp bounds for a frozen executable and both frozen readers.
The extra edge cases use precisely the same host image. -/
namespace AbiLean.AliasWitness
open AliasModel AliasReach AliasBasis
open AliasViews (Attained code limit Covers Legal)
set_option maxHeartbeats 50000000
set_option maxRecDepth 60000

theorem same_host : AliasEdges.host = host := rfl

theorem seeds : Seeds host := by
  intro i lt
  rcases (show i=0 ∨ i=1 ∨ i=2 ∨ i=3 ∨ i=4 by omega) with rfl|rfl|rfl|rfl|rfl
  · exact identical_seed
  · rw [← same_host]
    exact certify (normal_of_row AliasEdges.second3_ok) (cut := 4096) (by decide +kernel)
  · exact overlap_seed
  · rw [← same_host]
    exact certify (normal_of_row AliasEdges.second1_ok) (cut := 4096) (by decide +kernel)
  · exact split_seed

theorem sharp (i : Nat) (lt : i ≤ 4) : Exact host 12284 (12284+i) (2^(8*(4+i))) := by
  have count := exact_count (seeds i lt)
  rw [show min 4 (AliasCount.distance 12284 (12284+i)) = i by
    unfold AliasCount.distance
    omega] at count
  exact count

def rows := expected.flatten ++ AliasEdges.expected.flatten

theorem observed {e : Event} (mem : e ∈ rows) : Attained host e := by
  rcases List.mem_append.mp mem with a|a
  · exact from_table checked a
  · rw [← same_host]
    exact from_table AliasEdges.checked a

theorem onto : AliasViews.Onto host := by
  apply AliasBasis.onto seeds
  have all : ∀ j ∈ List.range 14, ∃ e ∈ rows, code e = j := by decide +kernel
  intro j lt
  obtain ⟨e,mem,eq⟩ := all j (List.mem_range.mpr lt)
  exact ⟨e,observed mem,eq⟩

theorem minimum :
    (∃ ss, Covers host (Legal host) ss ∧ ss.length = limit) ∧
    ∀ ss, Covers host (Legal host) ss → limit ≤ ss.length :=
  AliasViews.minimum onto

/-- Change each byte of either result in isolation. The disjoint seed
supplies the files, even for high bytes absent from the native runs. -/
def edits : List (Nat × Nat) :=
  [(8,11),(263,11),(65543,11),(16777223,11),(7,12),(7,267),(7,65547),(7,16777227)]

def observations := rows ++ edits.map (fun p => success p.1 p.2)

theorem all_observations {e : Event} (mem : e ∈ observations) : Attained host e := by
  rcases List.mem_append.mp mem with a|a
  · exact observed a
  obtain ⟨p,hit,rfl⟩ := List.mem_map.mp a
  have fits : ∀ p ∈ edits, p.1 < 2^32 ∧ p.2 < 2^32 := by decide +kernel
  exact all_pairs seeds (fits p hit).1 (fits p hit).2

open AliasContract

theorem realized : ∀ k ∈ catalog,
    ∃ c m, Domain host c ∧ Witness host disjoint c m k := by
  have all : ∀ k ∈ catalog, ∃ e ∈ observations, At 7 11 e k := by decide +kernel
  intro k hit
  obtain ⟨e,mem,tag⟩ := all k hit
  obtain ⟨c,m,obs⟩ := all_observations mem
  exact ⟨c,m,obs.domain,(witness_iff baseline obs).mpr tag⟩

theorem necessary {labels : List Cause}
    (full : ∀ c m, Domain host c → ¬ Keeps host c m 7 11 →
      ∃ k ∈ labels, Witness host disjoint c m k) : 30 ≤ labels.length := by
  rw [← size.1]
  apply FiniteViews.cardinality size.2
  intro k mem
  obtain ⟨c,m,dom,w⟩ := realized k mem
  obtain ⟨l,hit,z⟩ := full c m dom ((loss baseline dom).mpr ⟨k,mem,w⟩)
  exact (unique baseline dom w z).symm ▸ hit

theorem exit_realized : ∀ k ∈ AliasExit.catalog,
    ∃ c m, Domain host c ∧ AliasExit.Witness host disjoint c m k := by
  have all : ∀ k ∈ AliasExit.catalog, ∃ e ∈ observations, AliasExit.At 7 11 e k := by decide +kernel
  intro k hit
  obtain ⟨e,mem,tag⟩ := all k hit
  obtain ⟨c,m,obs⟩ := all_observations mem
  exact ⟨c,m,obs.domain,(AliasExit.witness_iff baseline obs).mpr tag⟩

theorem exit_necessary {labels : List AliasExit.Cause}
    (full : ∀ c m, Domain host c → ¬ AliasExit.KeepsExit host c m 123 →
      ∃ k ∈ labels, AliasExit.Witness host disjoint c m k) : 23 ≤ labels.length := by
  rw [← AliasExit.size.1]
  apply FiniteViews.cardinality AliasExit.size.2
  intro k mem
  obtain ⟨c,m,dom,w⟩ := exit_realized k mem
  obtain ⟨l,hit,z⟩ := full c m dom ((AliasExit.loss baseline dom).mpr ⟨k,mem,w⟩)
  exact (AliasExit.unique baseline dom w z).symm ▸ hit

#print axioms same_host
#print axioms sharp
#print axioms minimum
#print axioms necessary
#print axioms exit_necessary
end AbiLean.AliasWitness
