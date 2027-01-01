/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageViews
import AbiLean.PageModes

/-!
# Counting installations with every mode available

One selection is an installation, including the absent-file case.
All nine modes can be exercised for each selection. Each installation
has one normal view. A linked installation also covers both slot faults,
and a read reaching page four covers both operand faults at its first
denied index. These counts hide virtual addresses.
-/
namespace AbiLean.PageGroups
open DataFiles (Host)
open PageModel (Domain Seen Mode Event normal inspect)
open PageViews (Detail View view code limit Onto)
open PageRead (Denial)
open RelayFiles (File)
open FiniteViews (Views)

abbrev Candidate := Option File

def Shows (h : Host) (detail : Detail) (c : Candidate) (v : View) : Prop :=
  ∃ m ∈ PageModes.choices, PageViews.Shows h detail (c,m) v

def Covers (h : Host) (detail : Detail) (xs : Candidate → Prop) (ss : List Candidate) : Prop :=
  (∀ c ∈ ss, xs c) ∧ ∀ v, Views (Shows h detail) xs v ↔ Views (Shows h detail) (· ∈ ss) v

def Hit (h : Host) (c : Candidate) (k : Nat) : Prop :=
  ∃ m addr r, Seen h c m (.ran (.fault 10 addr k r))

def Seed (h : Host) (detail : Detail) (seed : List Candidate) : Prop :=
  (∀ c ∈ seed, Domain h c) ∧
  (seed.map (fun c => (inspect h c normal).map (code detail))).Nodup ∧
    ∀ k < 4, ∃ c ∈ seed, Hit h c k

variable {h : Host} {detail : Detail} {e : Event} {c : Candidate} {m : Mode}
  {pc addr k j : Nat} {r : Denial} {xs : Candidate → Prop} {ss seed : List Candidate}

private def skipFaults (i : Nat) : Nat := if i < 3 then i else i+10

private def labels (detail : Detail) : List (Option Nat) :=
  (List.range (limit detail - 10)).map (fun i => some (skipFaults i))

private theorem labels_length (detail : Detail) :
    (labels detail).length = limit detail - 10 := by simp [labels]

private theorem labels_distinct (detail : Detail) : (labels detail).Nodup := by
  apply List.pairwise_map.mpr
  apply (List.nodup_range (n := limit detail - 10)).imp
  intro a b diff eq
  have same := Option.some.inj eq
  apply diff
  unfold skipFaults at same
  split at same <;> split at same <;> omega

private theorem label_iff :
    some j ∈ labels detail ↔ j < limit detail ∧ (j < 3 ∨ 13 ≤ j) := by
  have lo : 13 ≤ limit detail := by cases detail <;> decide
  rw [labels,List.mem_map]
  constructor
  · rintro ⟨i,hit,eq⟩
    have := List.mem_range.mp hit
    have same := Option.some.inj eq
    unfold skipFaults at same
    split at same <;> omega
  · rintro ⟨lt,small|high⟩
    · exact ⟨j,List.mem_range.mpr (by omega),by simp [skipFaults,small]⟩
    · refine ⟨j-10,List.mem_range.mpr (by omega),?_⟩
      rw [skipFaults,if_neg (by omega),Nat.sub_add_cancel (by omega)]

private theorem no_fault (obs : Seen h c normal (.ran (.fault pc addr k r))) : False := by
  cases obs with
  | ran _ _ _ _ access =>
    cases access with
    | slot closed => cases closed
    | operand _ first =>
      have := first.2.2
      simp [PageModel.policy,normal] at this

private theorem normal_iff (obs : Seen h c m e) :
    some (code detail e) ∈ labels detail ↔ Seen h c normal e := by
  have lt := PageViews.code_lt detail (h := h) (e := e) ⟨c,m,obs⟩
  rw [label_iff,and_iff_right lt]
  cases obs with
  | dependency base eq fail => exact iff_of_true (by left; simp [code]) (.dependency base eq fail)
  | version base eq file fail => exact iff_of_true (by left; simp [code]) (.version base eq file fail)
  | symbol base eq file fail => exact iff_of_true (by left; simp [code]) (.symbol base eq file fail)
  | ran base present file linked access =>
    cases access with
    | @slot why _ =>
      apply iff_of_false _ no_fault
      cases why <;> simp [code,PageViews.faultCode,PageViews.reason]
    | @operand i why _ first =>
      apply iff_of_false _ no_fault
      have := first.1
      cases why <;> simp [code,PageViews.faultCode,PageViews.reason] <;> omega
    | returned _ _ left right =>
      apply iff_of_true
      · right; simp [code]
      · exact .ran base present file linked
          (.returned rfl (by intro t _; simp [PageModel.policy,normal]) left right)

private def output (h : Host) (detail : Detail) (c : Candidate) : Option Nat :=
  (inspect h c normal).map (code detail)

private theorem emitted (seen : Seen h c normal e) :
    output h detail c = some (code detail e) := by
  simp [output,seen.checked]

private theorem normal_view {t : Event} {d : Candidate} (a : Seen h c normal e)
    (b : Seen h d normal t) (eq : output h detail c = output h detail d) :
    view detail e = view detail t := by
  rw [emitted a,emitted b] at eq
  exact (PageViews.code_iff (h := h) (e := e) (e' := t)
    ⟨_,_,a⟩ ⟨_,_,b⟩).mp (Option.some.inj eq)

private theorem Hit.shows (hit : Hit h c k) (detail : Detail) (r : Denial) :
    Shows h detail c (.fault 10 k r) := by
  obtain ⟨m,addr,why,seen⟩ := hit
  have ranges := PageBound.fault_cases (h := h) (pc := 10) (addr := addr)
    (k := k) (r := why) ⟨_,_,seen⟩
  cases seen with
  | @ran u f d _ base present file linked access =>
    cases access with
    | operand _ first =>
      let mode : Mode := ⟨none,some r⟩
      have eq : k = 12288 - d.info.addend := by omega
      have new := PageModes.first (m := mode) (r := r) file rfl rfl (by omega)
      rw [← eq] at new
      exact ⟨mode,PageModes.exhaustive.2.2 _,_,.ran base present file linked
        (.operand rfl new),rfl⟩

private theorem slot_from_normal {d : Candidate} {x y s : Nat} {t : Event}
    (seen : Seen h d normal t) (same : view detail t = view detail (.ran (.returned x y s)))
    (r : Denial) : Shows h detail d (.fault 7 0 r) := by
  cases seen with
  | ran base present file linked _ =>
    let mode : Mode := ⟨some r,none⟩
    exact ⟨mode,PageModes.exhaustive.2.2 _,_,.ran base present file linked (.slot rfl),rfl⟩
  | _ => cases detail <;> simp [view] at same

private def NormalCover (h : Host) (detail : Detail) (xs : Candidate → Prop)
    (ss : List Candidate) : Prop :=
  ∀ j ∈ labels detail, Views (fun c k => output h detail c = k) xs j →
    Views (fun c k => output h detail c = k) (· ∈ ss) j

private theorem NormalCover.pick (cover : NormalCover h detail xs ss)
    (mem : xs c) (seen : Seen h c normal e) :
    ∃ d ∈ ss, ∃ t, Seen h d normal t ∧ view detail t = view detail e := by
  obtain ⟨d,inList,key⟩ := cover _ ((normal_iff seen).mpr seen) ⟨c,mem,emitted seen⟩
  obtain ⟨t,got,_⟩ := Option.map_eq_some.mp key
  have obs := PageModel.inspect_iff.mp got
  exact ⟨d,inList,t,obs,normal_view obs seen (key.trans (emitted seen).symm)⟩

private theorem NormalCover.slots (cover : NormalCover h detail xs ss)
    (mem : xs c) (seen : Seen h c m (.ran (.fault 7 addr 0 r))) :
    Views (Shows h detail) (· ∈ ss) (.fault 7 0 r) := by
  cases seen with
  | ran base present file linked _ =>
    obtain ⟨x,y,normalRun,_⟩ := PageModes.linked base present file linked
    obtain ⟨d,inList,t,obs,same⟩ := cover.pick mem normalRun
    exact ⟨d,inList,slot_from_normal obs same r⟩

private theorem event_cases (obs : Seen h c m e) :
    Seen h c normal e ∨ ∃ pc addr k r, e = .ran (.fault pc addr k r) := by
  cases e with
  | ran out =>
    cases out with
    | fault => exact .inr ⟨_,_,_,_,rfl⟩
    | returned =>
      left
      apply (normal_iff (detail := .exit) obs).mp
      rw [label_iff]
      exact ⟨PageViews.code_lt _ (h := h) ⟨_,_,obs⟩,by right; simp [code]⟩
  | _ =>
    left
    apply (normal_iff (detail := .exit) obs).mp
    rw [label_iff]
    decide

private theorem sufficient (sub : ∀ c ∈ ss, xs c)
    (cover : NormalCover h detail xs ss)
    (hits : ∀ k < 4, Views (Hit h) xs k → Views (Hit h) (· ∈ ss) k) :
    Covers h detail xs ss := by
  refine ⟨sub,fun v => ⟨?_,?_⟩⟩
  · rintro ⟨c,mem,m,_,e,obs,rfl⟩
    rcases event_cases obs with ordinary | ⟨pc,addr,k,r,rfl⟩
    · obtain ⟨d,inList,t,seen,same⟩ := cover.pick mem ordinary
      exact ⟨d,inList,normal,PageModes.exhaustive.2.2 _,t,seen,same⟩
    · rcases PageBound.fault_cases (h := h) (pc := pc) (addr := addr) (k := k)
        (r := r) ⟨_,_,obs⟩ with ⟨rfl,rfl,_⟩ | ⟨rfl,lt,_⟩
      · exact cover.slots mem obs
      · obtain ⟨d,inList,hit⟩ := hits k lt ⟨c,mem,m,addr,r,obs⟩
        exact ⟨d,inList,hit.shows detail r⟩
  · rintro ⟨c,mem,showing⟩
    exact ⟨c,sub c mem,showing⟩

/-- Pick one installation per normal code and at most four more,
one per attainable index of the denied operand byte. -/
theorem choose (h : Host) (detail : Detail) (xs : Candidate → Prop) :
    ∃ ss, ss.length ≤ limit detail - 10 + 4 ∧ Covers h detail xs ss := by
  obtain ⟨ns,nlen,nsSub,nsCover⟩ := FiniteViews.choose_views
    (fun c k => output h detail c = k) xs (labels detail)
  obtain ⟨fs,flen,fsSub,fsCover⟩ := FiniteViews.choose_views (Hit h) xs (List.range 4)
  rw [labels_length] at nlen
  rw [List.length_range] at flen
  refine ⟨ns ++ fs,by rw [List.length_append]; omega,sufficient ?_ ?_ ?_⟩
  · intro c mem
    exact (List.mem_append.mp mem).elim (nsSub c) (fsSub c)
  · intro j good seen
    obtain ⟨c,mem,ok⟩ := nsCover j good seen
    exact ⟨c,List.mem_append.mpr (.inl mem),ok⟩
  · intro k lt seen
    obtain ⟨c,mem,hit⟩ := fsCover k (List.mem_range.mpr lt) seen
    exact ⟨c,List.mem_append.mpr (.inr mem),hit⟩

/-- Each selected installation contributes just one code in normal mode,
even if another mode also returns successfully. -/
theorem lower (onto : Onto h detail) (cover : Covers h detail (Domain h) ss) :
    limit detail - 10 ≤ ss.length := by
  have size : (labels detail).length ≤ (ss.map (output h detail)).length := by
    apply FiniteViews.cardinality (labels_distinct detail)
    intro v mem
    cases v with
    | none => simp [labels] at mem
    | some j =>
      obtain ⟨e,⟨c,m,seen⟩,eq⟩ := onto j (label_iff.mp mem).1
      have dom := PageModel.domain_iff.mpr ⟨_,seen.checked⟩
      obtain ⟨d,inList,t,_,e',obs,same⟩ := (cover.2 _).mp
        ⟨c,dom,m,PageModes.exhaustive.2.2 _,e,seen,rfl⟩
      have key := (PageViews.code_iff (h := h) (e := e') (e' := e)
        ⟨_,_,obs⟩ ⟨_,_,seen⟩).mpr same
      have hit : some (code detail e') ∈ labels detail := by rwa [key,eq]
      have regular := (normal_iff obs).mp hit
      exact List.mem_map.mpr ⟨d,inList,by rw [emitted regular,key,eq]⟩
  rwa [labels_length,List.length_map] at size

private theorem remaining {α : Type} [DecidableEq α] {used all : List α}
    (fresh : used.Nodup) (sub : ∀ x ∈ used, x ∈ all) :
    ∃ rest : List α, used.length + rest.length = all.length ∧
      ∀ x ∈ all, x ∈ used ∨ x ∈ rest := by
  induction used generalizing all with
  | nil => exact ⟨all,by simp,by simp⟩
  | cons a used ih =>
    obtain ⟨out,tail⟩ := List.nodup_cons.mp fresh
    have inside := sub a (List.mem_cons_self _ _)
    have small : ∀ b ∈ used, b ∈ all.erase a := by
      intro b hb
      have ne : b ≠ a := fun e => out (e ▸ hb)
      exact (List.mem_erase_of_ne ne).mpr (sub b (List.mem_cons_of_mem _ hb))
    obtain ⟨rest,len,cases⟩ := ih tail small
    rw [List.length_erase_of_mem inside] at len
    have pos := List.length_pos_of_mem inside
    refine ⟨rest,by rw [List.length_cons]; omega,?_⟩
    intro x hx
    by_cases eq : x = a
    · exact .inl (List.mem_cons.mpr (.inl eq))
    · exact (cases x ((List.mem_erase_of_ne eq).mpr hx)).imp_left (List.mem_cons_of_mem _)

/-- A seed covers all four denied operand indices. If its normal codes
are distinct, each seed file can serve as the representative of its own
normal code, eliminating the four extra selections. -/
theorem Seed.extend (good : Seed h detail seed) :
    ∃ tail, (seed ++ tail).length ≤ limit detail - 10 ∧
      Covers h detail (Domain h) (seed ++ tail) := by
  obtain ⟨sub,distinct,hits⟩ := good
  have used : ∀ k ∈ seed.map (output h detail), k ∈ labels detail := by
    intro k mem
    obtain ⟨c,inList,rfl⟩ := List.mem_map.mp mem
    obtain ⟨e,obs⟩ := (sub c inList).total normal
    rw [emitted obs]
    exact (normal_iff obs).mpr obs
  obtain ⟨rest,len,cases⟩ := remaining distinct used
  rw [List.length_map,labels_length] at len
  obtain ⟨tail,le,chosen,more⟩ := FiniteViews.choose_views
    (fun c k => output h detail c = k) (Domain h) rest
  refine ⟨tail,by rw [List.length_append]; omega,sufficient ?_ ?_ ?_⟩
  · intro c mem
    exact (List.mem_append.mp mem).elim (sub c) (chosen c)
  · intro j mem seen
    rcases cases j mem with before | after
    · obtain ⟨c,hit,ok⟩ := List.mem_map.mp before
      exact ⟨c,List.mem_append.mpr (.inl hit),ok⟩
    · obtain ⟨c,hit,ok⟩ := more j after seen
      exact ⟨c,List.mem_append.mpr (.inr hit),ok⟩
  · intro k lt _
    obtain ⟨c,inList,hit⟩ := hits k lt
    exact ⟨c,List.mem_append.mpr (.inl inList),hit⟩

theorem minimum (onto : Onto h detail) (good : Seed h detail seed) :
    (∃ ss, Covers h detail (Domain h) ss ∧ ss.length = limit detail - 10) ∧
    ∀ ss, Covers h detail (Domain h) ss → limit detail - 10 ≤ ss.length := by
  obtain ⟨tail,le,cover⟩ := good.extend
  exact ⟨⟨_,cover,Nat.le_antisymm le (lower onto cover)⟩,fun _ => lower onto⟩

end AbiLean.PageGroups
