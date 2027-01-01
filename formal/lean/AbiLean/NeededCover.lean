/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededContract
import AbiLean.FiniteViews

/-!
# Observations of a frozen executable

The record pointer and its bytes depend on the executable alone. Any number
of catalogs, dependency graphs or providers can produce at most five
four-byte windows per call. The exit byte is determined by the two words.
-/
namespace AbiLean.NeededFiles
open GnuImage (Raw read)
open NeededMachine (Observation caller result)
open NeededBinding
open FiniteViews (Views)

variable {raw : Raw} {fs gs : List File} {a b c d : Patch} {o p : Observation}

/-- Read directly at the displacement in the original caller. -/
def field (raw : Raw) (off : Nat) : Option Nat := do
  let app ← GnuImage.parse raw true
  let .lea ptr ← caller (read app) app.entry | none
  ElfCall.word (read app) (ptr+off)

theorem frozen (ok : inspect raw fs = some (.returned a b o)) :
    field raw o.offA = some o.first ∧ field raw o.offB = some o.second ∧
    o.offA < 5 ∧ o.offB < 5 ∧ o.status = result o.first o.second % 256 := by
  obtain ⟨i,input,_,u,v,_,_,shape,_⟩ := returned_iff.mp ok
  obtain ⟨⟨lea,_⟩,_,⟨_,_,va,_,_,ba⟩,⟨_,_,vb,_,_,bb⟩,_,_,_,_,_,_,_,_,_,_,_,_,status⟩ := shape
  simp [field,(GnuImage.parse_iff _ _ _).mpr input.1,lea,va,vb,status]
  omega

theorem changed_displacement (old : inspect raw fs = some (.returned a b o))
    (new : inspect raw gs = some (.returned c d p)) :
    (o.first ≠ p.first → o.offA ≠ p.offA) ∧ (o.second ≠ p.second → o.offB ≠ p.offB) := by
  obtain ⟨fa,fb,_⟩ := frozen old
  obtain ⟨ga,gb,_⟩ := frozen new
  constructor
  · intro diff same
    rw [same] at fa
    exact diff (Option.some.inj (fa.symm.trans ga))
  · intro diff same
    rw [same] at fb
    exact diff (Option.some.inj (fb.symm.trans gb))

def windows (raw : Raw) := (List.range 5).map fun k => (field raw k).getD 0

def pairs (xs ys : List Nat) := xs.flatMap fun x =>
  ys.map fun y => Event.returned x y (result x y % 256)

private theorem pair_count (xs ys : List Nat) : (pairs xs ys).length = xs.length * ys.length := by
  induction xs with
  | nil => simp [pairs]
  | cons x xs ih =>
    unfold pairs at *
    simp only [List.flatMap_cons,List.length_append,List.length_map,ih,List.length_cons,Nat.succ_mul]
    omega

def cover (raw : Raw) : List Event :=
  .rejected .dependency :: .rejected .versionAdmission :: .rejected .name ::
  pairs (windows raw) (windows raw)

theorem cover_size (raw : Raw) : (cover raw).length = 28 := by
  simp only [cover,List.length_cons,pair_count]
  simp [windows]

theorem covers (valid : Domain raw fs) {e : Event} (seen : Seen raw fs e) : e ∈ cover raw := by
  obtain ⟨q,ok⟩ := domain_iff.mp valid
  rw [← (seen_iff ok).mp seen]
  cases q with
  | returned a b o =>
    obtain ⟨fa,fb,ba,bb,status⟩ := frozen ok
    refine List.mem_cons_of_mem _ (List.mem_cons_of_mem _ (List.mem_cons_of_mem _ ?_))
    refine List.mem_flatMap.mpr ⟨o.first,?_,List.mem_map.mpr ⟨o.second,?_,?_⟩⟩
    · exact List.mem_map.mpr ⟨o.offA,List.mem_range.mpr ba,by simp [fa]⟩
    · exact List.mem_map.mpr ⟨o.offB,List.mem_range.mpr bb,by simp [fb]⟩
    · simp [event,status]
  | _ => simp [event,cover]

/-- A possibly infinite family of deployment choices has a finite subfamily
with exactly its observations. Existence does not decide which choices
belong to an opaque family. -/
theorem representatives {xs : List File → Prop} (dom : ∀ s, xs s → Domain raw s) :
    ∃ ss : List (List File), ss.length ≤ 28 ∧ (∀ s ∈ ss, xs s) ∧
      ∀ e, Views (Seen raw) xs e ↔ Views (Seen raw) (· ∈ ss) e := by
  obtain ⟨ss,len,sub,hit⟩ := FiniteViews.choose_views (Seen raw) xs (cover raw)
  rw [cover_size] at len
  refine ⟨ss,len,sub,?_⟩
  intro e
  constructor
  · rintro ⟨s,mem,seen⟩
    exact hit e (covers (dom s mem) seen) ⟨s,mem,seen⟩
  · rintro ⟨s,mem,seen⟩
    exact ⟨s,sub s mem,seen⟩

theorem lower_bound {n : Nat}
    (real : ∃ es : List Event, es.length = n ∧ es.Nodup ∧
      ∀ e ∈ es, ∃ fs, Domain raw fs ∧ Seen raw fs e)
    {ss : List (List File)} (dom : ∀ s ∈ ss, Domain raw s)
    (full : ∀ e, Views (Seen raw) (Domain raw) e → Views (Seen raw) (· ∈ ss) e) :
    n ≤ ss.length := by
  obtain ⟨es,eq,distinct,realized⟩ := real
  let reports := ss.filterMap (fun fs => (inspect raw fs).map event)
  rw [← eq]
  refine Nat.le_trans (show es.length ≤ reports.length from FiniteViews.cardinality distinct ?_)
    (List.length_filterMap_le _ _)
  intro e mem
  obtain ⟨s,hs,seen⟩ := full e (realized e mem)
  obtain ⟨q,ok⟩ := domain_iff.mp (dom s hs)
  exact List.mem_filterMap.mpr ⟨s,hs,by simp [ok,(seen_iff ok).mp seen]⟩

end AbiLean.NeededFiles
