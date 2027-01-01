/- SPDX-License-Identifier: Apache-2.0 -/
import DataSharp
import PageWitness
import AbiLean.PageViews
import AbiLean.PageAlternatives
import AbiLean.PageExit
import AbiLean.PageContract
import AbiLean.PageRefinement

/-! Realizations, minimality and a file / zero-fill collision, with
one frozen client and the same two readers throughout. -/
namespace AbiLean.PageWitness
open PageModel PageContract
open PageBound (Attained)
open RelayFiles (File)
set_option maxRecDepth 30000
set_option maxHeartbeats 10000000

theorem same_host : host = DataWitness.host := rfl

theorem original : Keeps host DataWitness.baseline normal 7 11 := by
  rw [same_host]
  exact PageRefinement.preserves (DataAgreement.inspect_iff.mp DataWitness.baseline_ok)

def observations := DataWitness.expected.map PageRefinement.retain ++ expected.flatten

theorem attainable {e : Event} (mem : e ∈ observations) : Attained host e := by
  rcases List.mem_append.mp mem with earlier | matrix
  · obtain ⟨p,hit,rfl⟩ := List.mem_map.mp earlier
    have seen := List.mem_map_of_mem some hit
    rw [← DataWitness.checked] at seen
    obtain ⟨c,_,valid⟩ := List.mem_map.mp seen
    rw [same_host]
    exact ⟨c,normal,PageRefinement.preserves (DataAgreement.inspect_iff.mp valid)⟩
  · obtain ⟨row,hit,inside⟩ := List.mem_flatten.mp matrix
    have rows := List.mem_map_of_mem (List.map (@some Event)) hit
    rw [← checked] at rows
    obtain ⟨c,_,eq⟩ := List.mem_map.mp rows
    have seen := List.mem_map_of_mem some inside
    rw [← eq] at seen
    obtain ⟨m,_,valid⟩ := List.mem_map.mp seen
    exact ⟨c,m,inspect_iff.mp valid⟩

theorem realized : ∀ k ∈ catalog,
    ∃ c m, Domain host c ∧ Witness host DataWitness.baseline c m k := by
  have all : ∀ k ∈ catalog, ∃ e ∈ observations, At 7 e k := by decide +kernel
  intro k hit
  obtain ⟨e,mem,tag⟩ := all k hit
  obtain ⟨c,m,obs⟩ := attainable mem
  exact ⟨c,m,domain_iff.mpr ⟨_,obs.checked⟩,(witness_iff original obs).mpr tag⟩

theorem necessary {labels : List Cause}
    (full : ∀ c m, Domain host c → ¬ Keeps host c m 7 11 →
      ∃ k ∈ labels, Witness host DataWitness.baseline c m k) : 17 ≤ labels.length := by
  rw [← size.1]
  apply FiniteViews.cardinality size.2
  intro k mem
  obtain ⟨c,m,dom,w⟩ := realized k mem
  obtain ⟨l,hit,z⟩ := full c m dom ((loss original dom).mpr ⟨k,mem,w⟩)
  exact (unique original dom w z).symm ▸ hit

theorem exit_realized : ∀ k ∈ PageExit.catalog,
    ∃ c m, Domain host c ∧ PageExit.Witness host DataWitness.baseline c m k := by
  have all : ∀ k ∈ PageExit.catalog, ∃ e ∈ observations, PageExit.At 7 e k := by decide +kernel
  intro k hit
  obtain ⟨e,mem,tag⟩ := all k hit
  obtain ⟨c,m,obs⟩ := attainable mem
  exact ⟨c,m,domain_iff.mpr ⟨_,obs.checked⟩,(PageExit.witness_iff original obs).mpr tag⟩

theorem exit_necessary {labels : List PageExit.Cause}
    (full : ∀ c m, Domain host c → ¬ PageExit.KeepsExit host c m 123 →
      ∃ k ∈ labels, PageExit.Witness host DataWitness.baseline c m k) : 14 ≤ labels.length := by
  rw [← PageExit.size.1]
  apply FiniteViews.cardinality PageExit.size.2
  intro k mem
  obtain ⟨c,m,dom,w⟩ := exit_realized k mem
  obtain ⟨l,hit,z⟩ := full c m dom ((PageExit.loss original dom).mpr ⟨k,mem,w⟩)
  exact (PageExit.unique original dom w z).symm ▸ hit

theorem onto (detail : PageViews.Detail) : PageViews.Onto host detail := by
  intro j lt
  by_cases small : j < 13
  · have all : ∀ k ∈ List.range 13, ∃ e ∈ observations,
        PageViews.code .pair e = k ∧ PageViews.code .exit e = k := by decide +kernel
    obtain ⟨e,mem,a,b⟩ := all j (List.mem_range.mpr small)
    exact ⟨e,attainable mem,by cases detail <;> assumption⟩
  · have fit : j-13 < 2^32 := by cases detail <;> simp [PageViews.limit] at lt <;> omega
    have obs := PageRefinement.preserves (DataWitness.all_values (j-13) fit)
    rw [same_host]
    refine ⟨.ran (.returned (j-13) 11 (NeededMachine.result (j-13) 11 % 256)),
      ⟨_,_,obs⟩,?_⟩
    cases detail <;> simp [PageViews.code, PageViews.limit] at lt ⊢ <;> omega

open PageViews (Covers Legal limit)

theorem minimum (detail : PageViews.Detail) :
    (∃ ss, Covers host detail (Legal host) ss ∧ ss.length = limit detail) ∧
    ∀ ss, Covers host detail (Legal host) ss → limit detail ≤ ss.length :=
  PageViews.minimum (onto detail)

theorem first_two {c : Option File} {e t : Event} {es : List Event}
    (row : modes.map (inspect host c) = (e :: t :: es).map some) :
    inspect host c normal = some e ∧
    inspect host c ⟨none,some .protectedPage⟩ = some t := by
  simp only [modes,List.map_cons,List.cons.injEq] at row
  exact ⟨row.1,row.2.1⟩

open PageExecution (Runs runs_iff)

theorem zero_fill_collision {b : DataPlacement.Bases} (ok : PagePlacement.Placed b) :
    Runs host file2 normal b (.returned 1683309621 11 91) ∧
    Runs host bss2 normal b (.returned 17461 11 91) ∧
    ∀ c ∈ [file2,bss2], Runs host c ⟨none,some .protectedPage⟩ b
      (.fault 10 12288 2 .protectedPage) := by
  obtain ⟨v,w⟩ := first_two file2_ok
  obtain ⟨p,q⟩ := first_two bss2_ok
  refine ⟨(runs_iff ok).mpr v,(runs_iff ok).mpr p,?_⟩
  intro c mem
  rcases List.mem_cons.mp mem with rfl | hit
  · exact (runs_iff ok).mpr w
  · cases List.mem_singleton.mp hit
    exact (runs_iff ok).mpr q

open PageAlternatives (Includes)

/-- Even the full return pair plus PC, reason and byte index loses
information when a client can also observe the relative fault address. -/
theorem address_matters :
    (∀ d m, (inspect host bss4 m).map (PageViews.view d) =
      (inspect host bss5 m).map (PageViews.view d)) ∧
    ¬ Includes host bss4 bss5 ∧ ¬ Includes host bss5 bss4 := by
  obtain ⟨_,a⟩ := first_two bss4_ok
  obtain ⟨_,b⟩ := first_two bss5_ok
  refine ⟨?_,?_,?_⟩
  · intro d m
    have rows : modes.map (fun t => (inspect host bss4 t).map (PageViews.view d)) =
        modes.map (fun t => (inspect host bss5 t).map (PageViews.view d)) := by
      have l := congrArg (List.map (Option.map (PageViews.view d))) bss4_ok
      have r := congrArg (List.map (Option.map (PageViews.view d))) bss5_ok
      simpa only [List.map_map,Function.comp_def] using l.trans r.symm
    rw [← PageModes.inspect_normalize host bss4 m,← PageModes.inspect_normalize host bss5 m]
    exact List.map_inj_left.mp rows _ (PageModes.member m)
  · intro sub
    have hit := PageAlternatives.may_iff.mp (sub _ ⟨_,inspect_iff.mp a⟩)
    cases hit.unique (inspect_iff.mp b)
  · intro sub
    have hit := PageAlternatives.may_iff.mp (sub _ ⟨_,inspect_iff.mp b⟩)
    cases hit.unique (inspect_iff.mp a)

/-- Compare the relocation, the extent of the containing PT_LOAD and
the mapped bytes, so equal byte values alone cannot stand in for BSS. -/
def Boundary (i : GnuImage.Image) (p stop : Nat) (x y : UInt8) :=
  p = 12286 ∧
  (∃ s ∈ i.loads, s.flags = 6 ∧ s.va ≤ p ∧ s.va + s.filesz = stop ∧
    s.va + s.memsz = 16384) ∧
  PageImage.byte i p = some 0x35 ∧ PageImage.byte i (p+1) = some 0x44 ∧
  PageImage.byte i (p+2) = some x ∧ PageImage.byte i (p+3) = some y

instance (i p stop x y) : Decidable (Boundary i p stop x y) := by
  unfold Boundary
  infer_instance

private def boundaryCheck (c : Option File) (stop : Nat) (x y : UInt8) :=
  c.any fun f => (PageImage.parse f.2).any fun img =>
    (PageTables.ownerData img).any fun d => decide (Boundary img d.addend stop x y)

theorem provenance {u : DataFiles.Base} {f g : File} {d t : DataFiles.Data}
    (aa : file2 = some f) (bb : bss2 = some g)
    (a : PageFiles.Supplied u f d) (b : PageFiles.Supplied u g t) :
    Boundary d.img d.info.addend 16384 0x55 0x64 ∧
    Boundary t.img t.info.addend 12288 0 0 := by
  have proof : boundaryCheck file2 16384 0x55 0x64 = true ∧
      boundaryCheck bss2 12288 0 0 = true := by decide +kernel
  rw [aa,bb] at proof
  exact ⟨of_decide_eq_true (by simpa only [boundaryCheck,Option.any,
    (PageImage.parse_iff _ _).mpr a.1,(PageTables.owner_iff _ _).mpr a.2.1] using proof.1),
    of_decide_eq_true (by simpa only [boundaryCheck,Option.any,
    (PageImage.parse_iff _ _).mpr b.1,(PageTables.owner_iff _ _).mpr b.2.1] using proof.2)⟩

#print axioms provenance
#print axioms address_matters
#print axioms exit_necessary
#print axioms same_host
#print axioms necessary
#print axioms minimum
#print axioms zero_fill_collision
end AbiLean.PageWitness
