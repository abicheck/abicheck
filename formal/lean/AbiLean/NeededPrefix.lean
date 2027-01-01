/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.NeededLink

/-!
# Eager relocation up to the first unresolved import

The trace follows the relocation table, which can differ from call order.
The state at a lookup failure describes the writes already performed inside
the loader. It does not imply that control reached the executable's entry.
-/
namespace AbiLean.NeededPrefix
open DsoLoad (Bytes)
open DsoScope (First pick pick_none pick_some)
open DsoCall (Words relocate)
open NeededGraph NeededBinding NeededLink

/-- Patches in write order and the first lookup that stopped processing. -/
def commit (ts : List Target) : List Import → List Patch × Option Import
  | [] => ([], none)
  | r :: rs =>
    match pick (matchesKey r) ts with
    | none => ([], some r)
    | some t =>
      let rest := commit ts rs
      (⟨r,t⟩ :: rest.1, rest.2)

/-- Write each GOT word before looking up the next import. -/
def run (ts : List Target) (bias : Biases) (w : Words) : List Import → Words
  | [] => w
  | r :: rs =>
    match pick (matchesKey r) ts with
    | none => w
    | some t => run ts bias (relocate w r.got (bias t.owner) t.sym.value) rs

theorem run_eq_install (ts : List Target) (bias : Biases) (w : Words) (rs : List Import) :
    run ts bias w rs = install bias w (commit ts rs).1 := by
  induction rs generalizing w with
  | nil => rfl
  | cons r rs ih =>
    rw [run,commit]
    cases pick (matchesKey r) ts with
    | none => rfl
    | some t => exact ih _

private def forget : List Patch × Option Import → Except Import (List Patch)
  | (ps, none) => .ok ps
  | (_, some r) => .error r

private theorem forget_commit (ts : List Target) (rs : List Import) :
    forget (commit ts rs) = resolve ts rs := by
  induction rs with
  | nil => rfl
  | cons r rs ih =>
    rw [commit,resolve,← ih]
    cases pick (matchesKey r) ts with
    | none => rfl
    | some t => rcases commit ts rs with ⟨_,_ | _⟩ <;> rfl

variable {ts : List Target} {rs pre post : List Import} {ps : List Patch} {r : Import}

theorem commit_ok : commit ts rs = (ps, none) ↔ resolve ts rs = .ok ps := by
  rw [← forget_commit]
  rcases commit ts rs with ⟨_,_ | _⟩ <;> simp [forget]

theorem commit_plan : commit ts rs = (ps, none) ↔ Plan ts rs ps :=
  commit_ok.trans resolve_ok

theorem resolve_error_iff :
    resolve ts rs = .error r ↔ ∃ ps, commit ts rs = (ps, some r) := by
  rw [← forget_commit]
  rcases commit ts rs with ⟨_,_ | _⟩ <;> simp [forget]

/-- No suffix can affect a committed prefix ending at a failed lookup. -/
theorem stop_after (plan : Plan ts pre ps) (miss : ¬ HasSymbol ts r) (post : List Import) :
    commit ts (pre ++ r :: post) = (ps, some r) := by
  obtain ⟨rfl,body⟩ := plan
  induction ps with
  | nil =>
    have no : pick (matchesKey r) ts = none := by simpa [pick_none,HasSymbol] using miss
    simp [commit,no]
  | cons p ps ih =>
    have first := (pick_some _ _ _).mpr (body p (List.mem_cons_self _ _))
    have tail := ih (fun q h => body q (List.mem_cons_of_mem _ h))
    change commit ts (p.request :: (ps.map Patch.request ++ r :: post)) = _
    rw [commit,first,tail]

theorem commit_error : commit ts rs = (ps, some r) ↔
    ∃ pre post, rs = pre ++ r :: post ∧ Plan ts pre ps ∧ ¬ HasSymbol ts r := by
  constructor
  · intro h
    have first := resolve_error.mp (resolve_error_iff.mpr ⟨ps,h⟩)
    obtain ⟨before,after,rfl,found,miss⟩ := first
    obtain ⟨qs,ok⟩ := (resolve_total (ts := ts) (rs := before)).mpr (by simpa using found)
    have plan := resolve_ok.mp ok
    have eq := congrArg Prod.fst (h.symm.trans (stop_after plan miss after))
    change ps = qs at eq
    exact ⟨before,after,rfl,eq.symm ▸ plan,miss⟩
  · rintro ⟨before,after,rfl,plan,miss⟩
    exact stop_after plan miss after

/-- A word outside the committed slots stays unchanged, even with repeated slots. -/
theorem frame (bias : Biases) (w : Words) (a : Nat) (outside : a ∉ slots (commit ts rs).1) :
    run ts bias w rs a = w a := by
  rw [run_eq_install]
  exact untouched _ _ _ outside

private theorem split_slots (plan : Plan ts pre ps)
    (unique : ((pre ++ post).map Import.got).Nodup) :
    (slots ps).Nodup ∧ ∀ x ∈ post, x.got ∉ slots ps := by
  have eq : pre.map Import.got = slots ps := by rw [← plan.1,List.map_map]; rfl
  rw [List.map_append,eq,List.Nodup,List.pairwise_append] at unique
  exact ⟨unique.1,fun x mem h => unique.2.2 _ h _ (List.mem_map_of_mem _ mem) rfl⟩

theorem partial_installed (h : commit ts rs = (ps, some r))
    (unique : (rs.map Import.got).Nodup) (bias : Biases) (w : Words)
    {p : Patch} (mem : p ∈ ps) :
    run ts bias w rs p.request.got = some (address bias p.target) := by
  obtain ⟨_,_,rfl,plan,_⟩ := commit_error.mp h
  rw [run_eq_install,h]
  exact installed bias w (split_slots plan unique).1 mem

/-- The failing slot and all later slots retain their initial contents. -/
theorem unprocessed (plan : Plan ts pre ps) (miss : ¬ HasSymbol ts r)
    (unique : ((pre ++ r :: post).map Import.got).Nodup) (bias : Biases) (w : Words)
    {x : Import} (mem : x ∈ r :: post) :
    run ts bias w (pre ++ r :: post) x.got = w x.got := by
  apply frame
  rw [stop_after plan miss post]
  exact (split_slots plan unique).2 x mem

/-- Two relocations in table order, as in the missing second symbol fixture. -/
theorem two_slot_stop {a b : Import} {t : Target} (hit : First (matchesKey a) ts t)
    (miss : ¬ HasSymbol ts b) (distinct : a.got ≠ b.got) (bias : Biases) (w : Words) :
    commit ts [a,b] = ([⟨a,t⟩], some b) ∧
    run ts bias w [a,b] a.got = some (address bias t) ∧
    run ts bias w [a,b] b.got = w b.got := by
  have plan : Plan ts [a] [⟨a,t⟩] := ⟨rfl, by simpa using hit⟩
  have stopped := stop_after plan miss []
  have unique : ([a,b].map Import.got).Nodup := by simp [distinct]
  exact ⟨stopped,partial_installed stopped unique bias w (List.mem_cons_self _ _),
    unprocessed plan miss (post := []) unique bias w (List.mem_cons_self _ _)⟩

variable {c : Client} {ds : Catalog} {x : Bytes} {q : Requirement}

theorem fileMiss_iff : fileMiss c ds = some x ↔
    First (fun y => ¬ Available ds y) (order (graph ds) c.needed) x := by
  simp only [fileMiss,pick_some,present_iff]

theorem versionMiss_iff : versionMiss c ds = some q ↔
    First (fun v => ¬ Admitted c ds v) c.requirements q := by
  simp only [versionMiss,pick_some,accepts_iff]

theorem dependency_iff : link c ds = .dependency x ↔
    First (fun y => ¬ Available ds y) (order (graph ds) c.needed) x := by
  rw [link_eq,← fileMiss_iff]
  cases fileMiss c ds <;> cases versionMiss c ds <;>
    cases resolve (scope (loaded c ds)) c.imports <;> simp

theorem version_iff : link c ds = .version q ↔
    AllFiles c ds ∧ First (fun v => ¬ Admitted c ds v) c.requirements q := by
  rw [link_eq,← files_iff,← versionMiss_iff]
  cases fileMiss c ds <;> cases versionMiss c ds <;>
    cases resolve (scope (loaded c ds)) c.imports <;> simp

theorem symbol_prefix_iff : link c ds = .symbol r ↔ AllFiles c ds ∧ AllVersions c ds ∧
    ∃ ps, commit (scope (loaded c ds)) c.imports = (ps, some r) := by
  rw [link_eq,← files_iff,← versions_iff,← resolve_error_iff]
  cases fileMiss c ds <;> cases versionMiss c ds <;>
    cases resolve (scope (loaded c ds)) c.imports <;> simp

theorem symbol_iff : link c ds = .symbol r ↔ AllFiles c ds ∧ AllVersions c ds ∧
    First (fun x => ¬ Supplied c ds x) c.imports r := by
  rw [symbol_prefix_iff,← resolve_error_iff,resolve_error]
  simp only [supplied_iff]

end AbiLean.NeededPrefix
