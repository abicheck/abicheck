/- SPDX-License-Identifier: Apache-2.0 -/
import OriginClosed
import AbiLean.OriginUnique
import AbiLean.OriginAlternate

/-!
# What the descriptor labels cannot identify

For one fixed accepted baseline the entire annotated log is consistent
with every allowed return pair if the bytes attributed to its last key
are allowed to change. The set is exact even over other searches.
-/
namespace AbiLean.OriginLimit
open OriginReceipt
open OriginAlternate (claim changed)
open DiscoverAmbiguity (old path report)
open DiscoverPayload (edit Fits pair)
open DiscoverFormat (need Context)
open DiscoverTranscript (Evidence)
open OwnerPlacement (Bases)
open AliasWitness (host)
open OwnerModel (Report)
open GnuImage (Raw)
open OwnerPath (select)
open LiveSpace (Site)

set_option maxRecDepth 60000

private def search (raw : Raw) := path (need,raw)

private theorem chosen (raw : Raw) : select (search raw) need = some (need,raw) :=
  OwnerPath.select_iff.mpr ⟨[],0,[1],rfl,by simp [OwnerPath.Miss],rfl,0,rfl,rfl⟩

private theorem path_eq (raw : Raw) : DiscoverSearch.winner (search raw) need = some 0 := by
  have h : OwnerPath.Hit (search raw) need 0 (need,raw) := ⟨rfl,0,rfl,rfl⟩
  have tried := DiscoverSearch.found (pre := []) (post := [1]) rfl (by simp [OwnerPath.Miss]) h
  exact (DiscoverSearch.last_iff.mp (by rw [tried]; rfl)).1

private theorem list (raw : Raw) :
    OriginPlan.sites (search raw) none = [.left,.right,.owner] := by
  simp [OriginPlan.sites,chosen]

private theorem sameRows (c : Context) (b : Bases) (keys : Keys) (a d : Raw) :
    rows c (search a) none b keys = rows c (search d) none b keys := by
  have names : c.names (search a) = c.names (search d) := by
    simp only [DiscoverFormat.Context.names,path_eq]
  simp only [rows,list,List.flatMap_cons,List.flatMap_nil,block,names]

variable {c : Context} {b : Bases} {z x y : Nat} {e : Evidence} {cap : Capture}
  {r w : Report} {a d : Raw} {v : PhaseCheck.Policy}

private theorem replace (ok : Accepted v c host (search a) none b z e cap r)
    (other : DiscoverExit.verify c host (search d) none b z e = some w) :
    Accepted v c host (search d) none b z e (claim cap d) w := by
  obtain ⟨_,_,_,uniq,read,aligned⟩ := ok
  obtain ⟨cert,arg⟩ := (DiscoverExit.verify_iff v).mp other
  refine ⟨cert,arg,⟨_,chosen d⟩,?_,?_,?_⟩
  · have u := OriginAlternate.distinct (raw := d) uniq
    simpa only [Distinct,list] using u
  · have distinct := uniq.2
    simp [list] at distinct
    intro site mem
    rw [list] at mem
    obtain ⟨f,pick,found⟩ := read site (by rw [list]; exact mem)
    have alt := changed found (cap.keys .owner) d
    simp only [List.mem_cons,List.not_mem_nil,or_false] at mem
    rcases mem with rfl | rfl | rfl
    · exact ⟨f,pick,by rw [if_neg distinct.1.2] at alt; exact alt⟩
    · exact ⟨f,pick,by rw [if_neg distinct.2] at alt; exact alt⟩
    · exact ⟨(need,d),chosen d,by rw [if_pos rfl] at alt; exact alt⟩
  · rw [sameRows c b cap.keys a d] at aligned
    exact aligned

private theorem replace_iff {f g : RelayFiles.File} (n : f.1 = need) (m : g.1 = need)
    (pass : verify c host (path f) none b z e cap = some r) :
    verify c host (path g) none b z e (claim cap g.2) = some w ↔
      DiscoverExit.verify c host (path g) none b z e = some w := by
  rcases f with ⟨_,a⟩
  rcases g with ⟨_,d⟩
  cases n
  cases m
  rw [verify_iff PhaseCheck.ordinary]
  exact ⟨fun ok => ok.previous,fun other => replace (a := a) (d := d)
    ((verify_iff PhaseCheck.ordinary).mp pass) other⟩

variable (pass : verify c host (path old) none b z e cap = some r)
  (debug : z < 2^64)

include pass in
theorem baseline :
    c.valid none = true ∧ OwnerPlacement.Placed b ∧
    DiscoverExit.verify c host (path old) none b z e = some r := by
  have ok := (verify_iff PhaseCheck.ordinary).mp pass
  obtain ⟨_,discovery,_⟩ := ok.1
  exact ⟨discovery.1,ok.1.projection.1,ok.previous⟩

include pass debug

/-- A preprocessor that supplies both files can make consistent claims
about another pair without changing the log, tags, seals or addresses. -/
theorem edit_iff :
    verify c host (path (edit old x y)) none b z e
      (claim cap (edit old x y).2) = some (report x y) ↔ Fits true x y := by
  obtain ⟨valid,placed,prior⟩ := baseline pass
  exact (replace_iff (g := edit old x y) rfl rfl pass).trans
    (DiscoverExact.edit_iff valid placed debug prior)

/-- The upper bound allows arbitrary new search trees, keys, inventories
and preloads. The lower bound needs only the two words and one change
to the bytes attributed to the winning key. -/
theorem exact_count :
    (∀ i j : Fin (2^32), pair true i = pair true j → i = j) ∧
    ∀ x y, (∃ s pre keys samples w n,
      verify c host s pre b z e {cap with keys, samples} = some w ∧
        w.event = .returned x y n) ↔ ∃ i : Fin (2^32), pair true i = (x,y) := by
  obtain ⟨valid,placed,prior⟩ := baseline pass
  have prev := DiscoverExact.exact_count valid placed debug prior
  refine ⟨prev.1,fun x y => ⟨?_,?_⟩⟩
  · rintro ⟨s,pre,keys,samples,w,n,ok,ret⟩
    exact (prev.2 x y).mp ⟨_,_,_,n,((verify_iff PhaseCheck.ordinary).mp ok).previous,ret⟩
  · rintro ⟨i,eq⟩
    have fit := ((DiscoverPayload.pair_iff true i).mp eq).1
    exact ⟨_,_,cap.keys,(claim cap (edit old x y).2).samples,_,123,
      (edit_iff pass debug).mpr fit,rfl⟩

theorem bits_iff (k : Nat) :
    (∃ (meter : RelayFiles.File → Fin (2^k)) (decode : Fin (2^k) → Nat × Nat),
      ∀ x y, verify c host (path (edit old x y)) none b z e
        (claim cap (edit old x y).2) = some (report x y) →
        decode (meter (edit old x y)) = (x,y)) ↔ 32 ≤ k := by
  simp only [edit_iff pass debug]
  exact DiscoverBits.bits_iff true k

/-- Even the normalized evidence, bases and directory search can vary.
With no preload, the fixed host, the same descriptor log and agreement
on the independently obtained owner bytes leave exactly one pair. -/
theorem measured_iff :
    (∃ c' s' b' z' e' cap' w n, verify c' host s' none b' z' e' cap' = some w ∧
      cap.raw = cap'.raw ∧ inventory cap.samples (cap.keys .owner) =
        inventory cap'.samples (cap.keys .owner) ∧ w.event = .returned x y n) ↔
      x = 7 ∧ y = 11 := by
  obtain ⟨valid,placed,prior⟩ := baseline pass
  have ret : r.event = .returned 7 11 123 := congrArg OwnerModel.Report.event
    (DiscoverExact.baseline valid placed debug prior).2.1
  constructor
  · rintro ⟨c',s',b',z',e',cap',w,n,other,same,measured,event⟩
    have eq := (OriginUnique.unique pass other same measured).2
    cases eq
    cases event.symm.trans ret
    exact ⟨rfl,rfl⟩
  · rintro ⟨rfl,rfl⟩
    exact ⟨_,_,_,_,_,_,_,123,pass,rfl,rfl,ret⟩

end AbiLean.OriginLimit
