/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.RelayAgreement
import AbiLean.NeededCover

/-!
# Thirty-four observations for a fixed caller

A chain of any finite length still reads one of five windows. Infinite
tail transfers add one outcome before the first return and at most five
after it. Supplier names, load addresses, timing and trace length are
intentionally unobserved. Undefined steps do not count as divergence.
-/
namespace AbiLean.RelayFiles
open GnuImage (Raw)
open NeededBinding (Target)
open RelayPatch (Store)
open RelayWalk (Terminates)
open NeededFiles (field windows)
open FiniteViews (Views)

variable {raw : Raw} {fs : List File} {i : Input} {f : Frame} {m : Store}
  {a : Target} {x : Nat} {e : Event}

theorem terminal_window (h : Inputs raw fs i) (code : Caller i.app f)
    (done : Terminates (step i f.ptr m) a x) :
    ∃ off, off < 5 ∧ field raw off = some x := by
  induction done with
  | next _ _ ih => exact ih
  | stop edge =>
    cases step_iff.mp edge with
    | @stop d off width v _ _ body =>
      obtain ⟨_,_,load,_,_,bound⟩ := body
      exact ⟨off,by omega,by simp [field,(GnuImage.parse_iff _ _ _).mpr h.1,code.1.1,load]⟩

theorem in_windows (h : Inputs raw fs i) (code : Caller i.app f)
    (done : Terminates (step i f.ptr m) a x) : x ∈ windows raw := by
  obtain ⟨off,lt,hit⟩ := terminal_window h code done
  exact List.mem_map.mpr ⟨off,List.mem_range.mpr lt,by simp [hit]⟩

def pairs (xs ys : List Nat) := xs.flatMap fun x =>
  ys.map fun y => Event.ran (.returned x y)

def cover (raw : Raw) : List Event :=
  .rejected .dependency :: .rejected .versionAdmission :: .rejected .name ::
  .ran .cycleFirst :: ((windows raw).map (fun x => .ran (.cycleSecond x)) ++
    pairs (windows raw) (windows raw))

private theorem pair_count (xs ys : List Nat) : (pairs xs ys).length = xs.length * ys.length := by
  induction xs with
  | nil => simp [pairs]
  | cons x xs ih =>
    unfold pairs at *
    simp only [List.flatMap_cons,List.length_append,List.length_map,ih,List.length_cons,Nat.succ_mul]
    omega

theorem cover_size (raw : Raw) : (cover raw).length = 34 := by
  simp only [cover,List.length_cons,List.length_append,List.length_map,pair_count]
  simp [windows]

theorem covers (seen : Seen raw fs e) : e ∈ cover raw := by
  cases seen with
  | rejected _ failed => cases failed <;> simp [cover]
  | ran input _ start obs =>
    have code := start.2.1
    cases obs with
    | cycleFirst _ => simp [cover]
    | cycleSecond first _ =>
      simp [cover,in_windows input code first]
    | returned first second =>
      simp [cover,pairs,in_windows input code first,in_windows input code second]

/-- The family of catalogs may be infinite and include unsupported
inputs. Only actual observations have representatives. -/
theorem representatives (raw : Raw) (xs : List File → Prop) :
    ∃ ss : List (List File), ss.length ≤ 34 ∧ (∀ s ∈ ss, xs s ∧ Domain raw s) ∧
      ∀ e, Views (Seen raw) xs e ↔ Views (Seen raw) (· ∈ ss) e := by
  let good := fun s => xs s ∧ Domain raw s
  obtain ⟨ss,len,sub,hit⟩ := FiniteViews.choose_views (Seen raw) good (cover raw)
  rw [cover_size] at len
  refine ⟨ss,len,sub,?_⟩
  intro e
  constructor
  · rintro ⟨s,mem,seen⟩
    exact hit e (covers seen) ⟨s,⟨mem,all_inputs.mpr ⟨_,seen⟩⟩,seen⟩
  · rintro ⟨s,mem,seen⟩
    exact ⟨s,(sub s mem).1,seen⟩

theorem lower_bound {n : Nat}
    (real : ∃ es : List Event, es.length = n ∧ es.Nodup ∧
      ∀ e ∈ es, ∃ fs, Domain raw fs ∧ Seen raw fs e)
    {ss : List (List File)}
    (full : ∀ e, Views (Seen raw) (Domain raw) e → Views (Seen raw) (· ∈ ss) e) :
    n ≤ ss.length := by
  obtain ⟨es,eq,distinct,realized⟩ := real
  let reports := ss.filterMap (fun fs => (inspect raw fs).map event)
  rw [← eq]
  refine Nat.le_trans (show es.length ≤ reports.length from FiniteViews.cardinality distinct ?_)
    (List.length_filterMap_le _ _)
  intro e mem
  obtain ⟨s,hs,seen⟩ := full e (realized e mem)
  obtain ⟨q,ok⟩ := domain_iff.mp (all_inputs.mpr ⟨_,seen⟩)
  exact List.mem_filterMap.mpr ⟨s,hs,by simp [ok,(seen_iff ok).mp seen]⟩

end AbiLean.RelayFiles
