/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverSearch
import AbiLean.SealProjection

/-!
# A fixed client need not bound the number of distinct search traces

For any admitted hit prepend arbitrarily many distinct empty directories
while keeping the file, the complete startup observation and the report.
This concerns OwnerPath's unbounded list model. The glibc replay profile
fixes two directories. Finite failure reasons need not give a uniform
bound on full traces.
-/
namespace AbiLean.DiscoverLimit
open DiscoverSearch (Attempt attempts misses)
open AliasFiles (Host Primary Base)
open OwnerPath (Search Chosen select probe)
open RelayFiles (File)
open OwnerPlacement (Bases Placed)
open OwnerModel (Report)
open SealCertificate (Observed)
open SealScript (Mark)
open PageModel (Mode)

def order : Nat → List Nat
  | 0 => []
  | n+1 => (n+1) :: order n

theorem length (n : Nat) : (order n).length = n := by
  induction n <;> simp [order, *]

theorem bound {d n : Nat} (mem : d ∈ order n) : 0 < d ∧ d ≤ n := by
  induction n with
  | zero => simp [order] at mem
  | succ n ih =>
    rcases List.mem_cons.mp mem with rfl|m
    · omega
    · obtain ⟨_,_⟩ := ih m
      omega

def extend (f : File) (n : Nat) : Search :=
  ⟨order n ++ [0],[((0,f.1),0)],[(0,f.2)]⟩

theorem fresh (n : Nat) : 0 ∉ order n := fun h => (Nat.lt_irrefl 0) (bound h).1

theorem distinct (f : File) (n : Nat) : (extend f n).order.Nodup := by
  change (order n ++ [0]).Nodup
  induction n with
  | zero => simp [order]
  | succ n ih =>
    have missing : n+1 ∉ order n := fun m => (Nat.not_succ_le_self _) (bound m).2
    simp [order,missing,ih]

variable {h : Host} {s t : Search} {u : Base} {pre : Option File} {b : Bases}
  {z : Nat} {v : PhaseCheck.Policy} {m : Mode} {ev : List Mark} {r : Report}
  {f : File}

theorem path (f : File) (n : Nat) :
    attempts (extend f n) f.1 = misses (order n) ++ [(0,some f)] ∧
    select (extend f n) f.1 = some f := by
  have miss : OwnerPath.Miss (extend f n) f.1 (order n) := by
    intro d mem g hit
    have nonzero : d ≠ 0 := by rintro rfl; exact fresh n mem
    have fail : probe (extend f n) f.1 d = none := by
      have e : ((d,f.1) == (0,f.1)) = false := by simp [nonzero]
      simp [probe,extend,List.lookup,e]
    cases fail.symm.trans (OwnerPath.probe_iff.mpr hit)
  have hit : OwnerPath.Hit (extend f n) f.1 0 f := by
    exact OwnerPath.probe_iff.mp (by simp [probe,extend,List.lookup])
  exact ⟨DiscoverSearch.found (post := []) rfl miss hit,
    OwnerPath.select_iff.mpr ⟨order n,0,[],rfl,miss,hit⟩⟩

theorem congr (main : Primary h u) (same : select s u.need = select t u.need)
    (placed : Placed b) :
    Observed v h s pre b z m ev r ↔ Observed v h t pre b z m ev r := by
  rw [← SealCertificate.projection placed,← SealCertificate.projection placed]
  simp only [SealCertificate.inspect,SealDomain.parse,PhaseFiles.parse,
    AliasFiles.parseBase_iff.mpr main,bind,Option.some_bind,OwnerSearch.inspect_of main,same]

theorem unbounded (main : Primary h u) (hit : Chosen s u.need (some f))
    (placed : Placed b) (run : Observed v h s pre b z m ev r) (n : Nat) :
    ∃ t : Search, t.order.Nodup ∧ select t u.need = some f ∧
      (attempts t u.need).length = n+1 ∧ Observed v h t pre b z m ev r := by
  obtain ⟨trace,pick⟩ := path f n
  rw [hit.name] at trace pick
  exact ⟨extend f n,distinct f n,pick,by simp [trace,misses,length],
    (congr main ((OwnerPath.select_iff.mpr hit).trans pick.symm) placed).mp run⟩

theorem outside (main : Primary h u) (hit : Chosen s u.need (some f))
    (placed : Placed b) (run : Observed v h s pre b z m ev r)
    (suite : List (List Attempt)) :
    ∃ t : Search, t.order.Nodup ∧ select t u.need = some f ∧
      attempts t u.need ∉ suite ∧ Observed v h t pre b z m ev r := by
  obtain ⟨t,unique,chosen,len,obs⟩ := unbounded main hit placed run suite.flatten.length
  refine ⟨t,unique,chosen,?_,obs⟩
  intro mem
  obtain ⟨a,b,eq⟩ := List.append_of_mem mem
  rw [eq,List.flatten_append,List.flatten_cons,List.length_append,List.length_append] at len
  omega

end AbiLean.DiscoverLimit
