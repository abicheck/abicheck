/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeCompleteness

/-!
# Coverage from input conditions

A supported scope need not have a binding, a resolution certificate or
even a matching file. Only the first matching directory entry and the
loaded prefix need well-formed metadata. The executable and winning
function need the instruction grammar only when they can run together.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoTables DsoCall

def Metadata (app : Bytes) (s : Scope) : Prop :=
  ∃ c n ds, Client app c n ∧ Loaded n s.earlier ds ∧
    ∀ f, First (fileMatch n) s.entries f → ∃ d, File f.2 d ∧ d.sym.library = n.library

def Supported (app : Bytes) (s : Scope) : Prop :=
  Metadata app s ∧
  ∀ c n ds d w, Client app c n → Loaded n s.earlier ds → Candidate n s.entries d →
    d.sym.version = n.version → First (exports n) (ds ++ [d]) w →
    ∃ o, Shape c.rx w.image.rx n.got w.sym.value w.sym.size o

variable {app : Bytes} {s : Scope} {c : Image} {n : Need} {entries : List Entry}
  {ds : List Object} {d : Object}

theorem Candidate.at_first (a : Candidate n entries d) {f : Entry}
    (h : First (fileMatch n) entries f) : File f.2 d ∧ d.sym.library = n.library := by
  obtain ⟨g,hg,file,same⟩ := a
  have eq := Option.some.inj (((pick_some _ _ _).mpr hg).symm.trans ((pick_some _ _ _).mpr h))
  subst f
  exact ⟨file,same⟩

theorem metadata_iff : Metadata app s ↔ ∃ r, Resolution app s r := by
  constructor
  · rintro ⟨c,n,ds,cli,loaded,files⟩
    have enough : ∀ r, Search c n ds s.entries r → ∃ r, Resolution app s r :=
      fun r h => ⟨r,c,n,ds,cli,loaded,h⟩
    cases probe : pick (fileMatch n) s.entries with
    | none => exact enough .absent (.absent ((pick_none _ _).mp probe))
    | some f =>
      have first := (pick_some _ _ _).mp probe
      obtain ⟨d,file,same⟩ := files f first
      have hit : Candidate n s.entries d := ⟨f,first,file,same⟩
      by_cases ok : d.sym.version = n.version
      · cases win : pick (exports n) (ds ++ [d]) with
        | none => exact enough .symbol (.symbol hit ok ((pick_none _ _).mp win))
        | some w => exact enough _ (.bound hit ok ((pick_some _ _ _).mp win))
      · exact enough .version (.version hit ok)
  · rintro ⟨_,c,n,ds,cli,loaded,search⟩
    refine ⟨c,n,ds,cli,loaded,?_⟩
    intro f first
    cases search with
    | absent miss =>
      obtain ⟨pre,post,eq,_,ok⟩ := first
      exact (miss f (by simp [eq]) ok).elim
    | version hit _ | symbol hit _ _ | bound hit _ _ => exact ⟨_,hit.at_first first⟩

theorem supported_iff : Supported app s ↔ Profile app s := by
  constructor
  · rintro ⟨metadata,code⟩
    obtain ⟨r,h⟩ := metadata_iff.mp metadata
    refine ⟨r,h,?_⟩
    obtain ⟨c,n,ds,cli,loaded,search⟩ := h
    cases search with
    | absent _ | version _ _ | symbol _ _ _ => trivial
    | bound hit ver winner => exact code _ _ _ _ _ cli loaded hit ver winner
  · rintro ⟨r,h,able⟩
    refine ⟨metadata_iff.mpr ⟨r,h⟩,?_⟩
    intro c n ds d w cli loaded hit ver winner
    have bound : Resolution app s (.bound c n w) :=
      ⟨c,n,ds,cli,loaded,.bound hit ver winner⟩
    cases h.unique bound
    exact able

theorem all_inputs :
    (Metadata app s ↔ ∃ r, link app s = some r) ∧
    (Supported app s ↔ ∃ q, inspect app s = some q) := by
  exact ⟨by simp only [metadata_iff,link_iff],supported_iff.trans profile_iff⟩

end AbiLean.DsoScope
