/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededBinding

/-!
# Eager relocation at object-relative slots

The import belongs to a requester. The selected definition belongs to
a provider. Equal offsets in two requesters need not alias. The scope
is fixed while relocations are applied, including those of DSOs.
-/
namespace AbiLean.RelayPatch
open DsoLoad (Bytes)
open DsoScope (First pick pick_some pick_none)
open NeededBinding

/-- The executable has no SONAME. -/
abbrev Owner := Option Bytes
abbrev Location := Owner × Nat

structure Request where
  requester : Owner
  entry : Import
  deriving DecidableEq, Repr

def Request.slot (r : Request) : Location := (r.requester,r.entry.got)

structure Write where
  request : Request
  target : Target
  deriving DecidableEq, Repr

def Write.slot (p : Write) := p.request.slot

def commit (ts : List Target) : List Request → List Write × Option Request
  | [] => ([],none)
  | r :: rs =>
    match pick (matchesKey r.entry) ts with
    | none => ([],some r)
    | some t =>
      let (ps,bad) := commit ts rs
      (⟨r,t⟩::ps,bad)

def Plan (ts : List Target) (rs : List Request) (ps : List Write) : Prop :=
  ps.map Write.request = rs ∧ ∀ p ∈ ps, First (matchesKey p.request.entry) ts p.target

def Missing (ts : List Target) (r : Request) := ¬ HasSymbol ts r.entry

variable {ts : List Target} {rs pre post : List Request} {ps : List Write} {r : Request}
  {p : Write} {t : Target} {bad : Option Request}

theorem none_iff : pick (matchesKey r.entry) ts = none ↔ Missing ts r := by
  simp [pick_none,Missing,HasSymbol]

def Ended (ts : List Target) (after : List Request) : Option Request → Prop
  | none => after = []
  | some r => Missing ts r

theorem split (h : commit ts rs = (ps,bad)) :
    ∃ before after, rs = before ++ bad.toList ++ after ∧ Plan ts before ps ∧
      Ended ts after bad := by
  induction rs generalizing ps bad with
  | nil =>
    cases h
    exact ⟨[],[],rfl,⟨rfl,by simp⟩,rfl⟩
  | cons r rs ih =>
    rw [commit] at h
    cases found : pick (matchesKey r.entry) ts with
    | none =>
      rw [found] at h
      cases h
      exact ⟨[],rs,rfl,⟨rfl,by simp⟩,none_iff.mp found⟩
    | some t =>
      rw [found] at h
      obtain ⟨tail,failure,eqTail⟩ : ∃ ps bad, commit ts rs = (ps,bad) := ⟨_,_,rfl⟩
      rw [eqTail] at h
      cases h
      obtain ⟨before,after,eq,plan,last⟩ := ih eqTail
      refine ⟨r :: before,after,by rw [eq]; rfl,⟨by simp [plan.1],?_⟩,last⟩
      intro p mem
      rcases List.mem_cons.mp mem with rfl | later
      · exact (pick_some _ _ _).mp found
      · exact plan.2 _ later

theorem before_stop (plan : Plan ts pre ps) (endState : commit ts post = ([],bad)) :
    commit ts (pre ++ post) = (ps,bad) := by
  obtain ⟨rfl,winners⟩ := plan
  induction ps with
  | nil => exact endState
  | cons p ps ih =>
    have win := (pick_some _ _ _).mpr (winners p (by simp))
    have tail := ih (fun q h => winners q (List.mem_cons_of_mem _ h))
    rw [List.map_cons,List.cons_append,commit,win,tail]

theorem success_iff : commit ts rs = (ps,none) ↔ Plan ts rs ps := by
  constructor
  · intro h
    obtain ⟨pre,post,eq,plan,last⟩ := split h
    change post = [] at last
    simp [last] at eq
    rw [eq]
    exact plan
  · intro plan
    simpa using before_stop (post := []) plan (bad := none) rfl

theorem error_iff : commit ts rs = (ps,some r) ↔
    ∃ pre post, rs = pre ++ r :: post ∧ Plan ts pre ps ∧ Missing ts r := by
  constructor
  · intro h
    obtain ⟨pre,post,eq,plan,last⟩ := split h
    exact ⟨pre,post,by simpa using eq,plan,last⟩
  · rintro ⟨pre,post,rfl,plan,missing⟩
    exact before_stop plan (by rw [commit,none_iff.mpr missing])

theorem Plan.winner (plan : Plan ts rs ps) (mem : r ∈ rs) :
    ∃ t, First (matchesKey r.entry) ts t ∧ Write.mk r t ∈ ps := by
  rw [← plan.1] at mem
  obtain ⟨⟨r,t⟩,h,rfl⟩ := List.mem_map.mp mem
  exact ⟨t,plan.2 _ h,h⟩

theorem Plan.has (plan : Plan ts rs ps) (mem : r ∈ rs) : HasSymbol ts r.entry := by
  obtain ⟨t,win,_⟩ := plan.winner mem
  exact ⟨t,First.member _ win,by obtain ⟨_,_,_,_,ok⟩ := win; exact ok⟩

theorem total : (∃ ps, Plan ts rs ps) ↔ ∀ r ∈ rs, HasSymbol ts r.entry := by
  constructor
  · rintro ⟨_,ok⟩ r mem
    exact ok.has mem
  · intro present
    match h : commit ts rs with
    | (ps,none) => exact ⟨ps,success_iff.mp h⟩
    | (ps,some r) =>
      obtain ⟨pre,post,eq,_,miss⟩ := error_iff.mp h
      exact (miss (present r (by simp [eq]))).elim

/-- Exact first failure, including the requesting object. -/
theorem first_error : (∃ ps, commit ts rs = (ps,some r)) ↔ First (Missing ts) rs r := by
  constructor
  · rintro ⟨_,err⟩
    obtain ⟨pre,post,h,ok,miss⟩ := error_iff.mp err
    exact ⟨pre,post,h,fun _ mem no => no (ok.has mem),miss⟩
  · rintro ⟨pre,post,eq,hit,miss⟩
    obtain ⟨ps,ok⟩ := (total (ts := ts) (rs := pre)).mpr (fun x h => Classical.byContradiction (hit x h))
    exact ⟨ps,error_iff.mpr ⟨pre,post,eq,ok,miss⟩⟩

abbrev Store := Location → Option Target

def install (initial : Store) : List Write → Store
  | [] => initial
  | p :: rest => install (fun k => if k = p.slot then some p.target else initial k) rest

theorem frame {loc : Location} (w : Store) (outside : loc ∉ ps.map Write.slot) :
    install w ps loc = w loc := by
  induction ps generalizing w with
  | nil => rfl
  | cons p ps ih =>
    simp only [List.map_cons,List.mem_cons,not_or] at outside
    rw [install,ih _ outside.2,if_neg outside.1]

theorem installed (w : Store) (unique : (ps.map Write.slot).Nodup) (mem : p ∈ ps) :
    install w ps p.slot = some p.target := by
  induction ps generalizing w with
  | nil => cases mem
  | cons q ps ih =>
    obtain ⟨fresh,tail⟩ := List.nodup_cons.mp unique
    rw [install]
    rcases List.mem_cons.mp mem with rfl | later
    · rw [frame _ fresh,if_pos rfl]
    · exact ih _ tail later

theorem Plan.slots (plan : Plan ts rs ps) :
    ps.map Write.slot = rs.map Request.slot := by
  rw [← plan.1,List.map_map]
  rfl

theorem Plan.word (plan : Plan ts rs ps) (unique : (rs.map Request.slot).Nodup)
    (w : Store) (mem : r ∈ rs) :
    ∃ t, First (matchesKey r.entry) ts t ∧ install w ps r.slot = some t := by
  obtain ⟨t,first,hit⟩ := plan.winner mem
  rw [← plan.slots] at unique
  exact ⟨t,first,installed w unique hit⟩

theorem partial_state (err : commit ts rs = (ps,some r))
    (unique : (rs.map Request.slot).Nodup) (w : Store) :
    ∃ pre post, rs = pre ++ r :: post ∧ Plan ts pre ps ∧ Missing ts r ∧
      (∀ p ∈ ps, install w ps p.slot = some p.target) ∧
      ∀ x ∈ r :: post, install w ps x.slot = w x.slot := by
  obtain ⟨pre,post,rfl,plan,miss⟩ := error_iff.mp err
  rw [List.map_append,← plan.slots,List.Nodup,List.pairwise_append] at unique
  refine ⟨pre,post,rfl,plan,miss,fun _ h => installed w unique.1 h,?_⟩
  intro x mem
  exact frame w (fun bad => unique.2.2 _ bad _ (List.mem_map_of_mem _ mem) rfl)

theorem confluent {ss : List Request} {qs : List Write} (left : Plan ts rs ps)
    (right : Plan ts ss qs) (unique : (rs.map Request.slot).Nodup)
    (perm : rs.Perm ss) (w : Store) : install w ps = install w qs := by
  funext loc
  by_cases h : loc ∈ rs.map Request.slot
  · obtain ⟨r,mem,rfl⟩ := List.mem_map.mp h
    obtain ⟨a,ha,va⟩ := left.word unique w mem
    obtain ⟨b,hb,vb⟩ := right.word ((perm.map _).nodup_iff.mp unique) w (perm.mem_iff.mp mem)
    have eq := ((pick_some _ _ _).mpr ha).symm.trans ((pick_some _ _ _).mpr hb)
    exact va.trans (eq.trans vb.symm)
  · rw [frame w (by rwa [left.slots]),frame w (by rw [right.slots]; exact mt (perm.map _).mem_iff.mpr h)]

end AbiLean.RelayPatch
