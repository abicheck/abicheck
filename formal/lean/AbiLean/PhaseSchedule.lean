/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PhaseCache
import AbiLean.PhaseLast
import AbiLean.PhaseLoop

/-!
# Scheduled table uses and a terminating indexed relocation machine

A schedule chooses which objects to revisit at a particular relocation
index. The machine chooses the write from the new decode. The reference
tape is used by the proof and the independent prefix checker only.
-/
namespace AbiLean.PhaseSchedule
open PhaseData PhaseFrame
open LiveSpace (Site base)
open LiveInstall (Order)
open OwnerPlacement (Bases Placed)
open PhaseLast (Query)
open DataPlan (Patch applyAll)
open LiveLoop (Tape)
open LivePlan (Status)
open DataMemory (Memory)

abbrev Visit := Nat → Site → Bool

/-- Startup has already populated the cache. For the standard order,
the second initializer uses the required provider, each binding uses
its consumer and candidate providers, and the last two calls use the
readers and the client. A stop may check the same cached inputs. -/
def byObject (two : Bool) : Visit := fun n s =>
  match n with
  | 0 => false
  | 1 => s == .owner
  | 2 => s == .right || s == .owner || s == .extra
  | 3 => s == .left || s == .owner || s == .extra
  | _ =>
    if two && n < 6 then s == .extra
    else if n < (if two then 8 else 6) then s == .app || s == .left || s == .right
    else false

def read (o : Order) (v : Visit) (x : Inputs) (b : Bases) : PhaseLoop.Read Status :=
  fun n m => (refresh x b (v n) m).map fun y => o.plan (tape y b)

def reads (x : Inputs) (b : Bases) (ps : List Patch) (active : Site → Bool) :=
  ((members x).filter active).flatMap fun s =>
    (body x s).map fun w => Query.mk ps ⟨base b s+w.start,w.size⟩

/-- The cache fill and the last stop test are both included.
The initialization stores precede the first table read. -/
def queries (x : Inputs) (b : Bases) (prep ps : List Patch) (v : Visit) :=
  reads x b prep (fun _ => true) ++ (List.range (ps.length+1)).flatMap fun n =>
    reads x b (prep ++ ps.take n) (v n)

def check (x : Inputs) (b : Bases) (prep ps : List Patch) (v : Visit) :=
  PhaseLast.check (initial x b) (queries x b prep ps v)

variable {x : Inputs} {b : Bases} {z : Nat} {o : Order} {v : Visit} {n : Nat}
  {ps prep front rest : List Patch} {active : Site → Bool} {q : Query} {m : Memory}

theorem append (m : Memory) (a c : List Patch) :
    applyAll m (a ++ c) = applyAll (applyAll m a) c := by
  induction a generalizing m with
  | nil => rfl
  | cons _ _ ih => exact ih _

theorem reads_iff : q ∈ reads x b ps active ↔
    ∃ s ∈ members x, active s = true ∧ ∃ w ∈ body x s,
      q = ⟨ps,⟨base b s+w.start,w.size⟩⟩ := by
  simp only [reads,List.mem_flatMap,List.mem_filter,List.mem_map, and_assoc]
  simp only [eq_comm (a := q)]

private theorem indexed : q ∈ queries x b prep ps v ↔
    q ∈ reads x b prep (fun _ => true) ∨
      ∃ n ≤ ps.length, q ∈ reads x b (prep ++ ps.take n) (v n) := by
  simp only [queries,List.mem_append,List.mem_flatMap,List.mem_range,Nat.lt_succ_iff]

theorem mapped (valid : Valid x) (placed : Placed b) (prep ps : List Patch) (v : Visit) :
    PhaseLast.Mapped (initial x b) (queries x b prep ps v) := by
  have go {r : List Patch} {a : Site → Bool} {q : Query} (h : q ∈ reads x b r a) :
      ∃ bs, LiveMap.fetch (initial x b) q.window.start q.window.size = some bs := by
    obtain ⟨s,ms,_,w,mw,rfl⟩ := reads_iff.mp h
    obtain ⟨bs,hit⟩ := (valid.tables ms).2 w mw
    exact ⟨bs, valid.mapped placed ms hit⟩
  intro q h
  rcases indexed.mp h with startup|⟨_,_,later⟩
  · exact go startup
  · exact go later

/-- Exact for the bytes actually queried at the stated times, even
if a previous difference has been masked. No separation test is assumed. -/
theorem exact_iff (valid : Valid x) (placed : Placed b) :
    check x b prep ps v = true ↔
    ∀ q ∈ queries x b prep ps v, LiveMap.fetch (applyAll (initial x b) q.prior)
      q.window.start q.window.size = LiveMap.fetch (initial x b) q.window.start q.window.size :=
  PhaseLast.fetches_iff (mapped valid placed prep ps v)

theorem reload (valid : Valid x) (placed : Placed b) (ok : check x b prep ps v = true)
    (prefixEq : ps = front ++ rest) :
    refresh x b (v front.length) (applyAll (applyAll (initial x b) prep) front) = some x := by
  apply refresh_eq valid
  intro s ms act w mw
  have m : Query.mk (prep ++ front) ⟨base b s+w.start,w.size⟩ ∈ queries x b prep ps v := by
    refine indexed.mpr (.inr ⟨front.length,by simp [prefixEq],?_⟩)
    rw [prefixEq,List.take_left]
    exact reads_iff.mpr ⟨s,ms,act,w,mw,rfl⟩
  have same := (exact_iff valid placed).mp ok _ m
  obtain ⟨_,hit⟩ := (valid.tables ms).2 w mw
  rw [hit, ← append]
  exact same.trans (valid.mapped placed ms hit)

theorem safe (ok : Safe x b z) (fits : LiveLayout.Fits x.u b ps) (v : Visit) :
    check x b (updates x b z) ps v = true := by
  obtain ⟨⟨_,a⟩,⟨_,c⟩,_⟩ := ok.valid
  have valid := AliasPlacement.valid a c
  apply PhaseLast.check_iff.mpr
  intro q h
  rcases indexed.mp h with startup|⟨n,_,later⟩
  · obtain ⟨s,ms,_,w,mw,rfl⟩ := reads_iff.mp startup
    exact ok.unaffected ms _ w mw
  · obtain ⟨s,ms,_,w,mw,rfl⟩ := reads_iff.mp later
    intro j lt
    dsimp only at lt ⊢
    rw [append]
    have sub : ps.take n ⊆ ps := List.take_subset _ _
    exact (LiveLayout.same ok.placed valid (ok.body_guard ms)
      (fits.subset sub) w mw j lt).trans (ok.unaffected ms _ w mw j lt)

theorem fresh (valid : Valid x) (placed : Placed b)
    (checked : check x b prep (o.plan (tape x b)).writes v = true)
    (front rest : List Patch) (eq : (o.plan (tape x b)).writes = front ++ rest) :
    read o v x b front.length (applyAll (applyAll (initial x b) prep) front) =
      some (o.plan (tape x b)) := by
  rw [read,reload valid placed checked eq]
  rfl

theorem run_iff (valid : Valid x) (placed : Placed b)
    (checked : check x b prep (o.plan (tape x b)).writes v = true) {status : Status} :
    PhaseLoop.Run (read o v x b) (applyAll (initial x b) prep) 0 ps status ↔
    ps = (o.plan (tape x b)).writes ∧ status = (o.plan (tape x b)).stop :=
  PhaseLoop.run_iff (fresh valid placed checked)

theorem finite (valid : Valid x) (placed : Placed b)
    (checked : check x b prep (o.plan (tape x b)).writes v = true) :
    ¬ PhaseLoop.Infinite (read o v x b) (applyAll (initial x b) prep) 0 :=
  (PhaseLoop.run (fresh valid placed checked)).finite

theorem limit (valid : Valid x) (o : Order) (b : Bases) :
    (o.plan (tape x b)).writes.length < 9 := by
  rw [(o.permutation _).length_eq]
  obtain ⟨⟨_,a⟩,⟨_,c⟩,earlier⟩ := valid
  unfold tape
  split
  · exact Nat.lt_succ_of_le (Nat.le_trans (LivePlan.single_prefix a c b).length_le
      (by simp [AliasPlacement.patches]))
  · rename_i t hit
    obtain ⟨_,p⟩ := earlier t hit
    exact Nat.lt_succ_of_le (Nat.le_trans (LivePlan.dual_prefix a c p b).length_le
      (by rw [(LivePlan.interleave_perm _).length_eq]; simp [OwnerPlacement.patches]))

end AbiLean.PhaseSchedule
