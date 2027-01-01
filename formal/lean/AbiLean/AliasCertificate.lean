/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasReach
import AbiLean.AliasContract
import AbiLean.AliasExit

/-!
# Comparing complete installations

Loader refusal uses graph paths or the first missing request after
a successfully resolved prefix. Once installed, observations require
a real run of the model's instruction decoder in relocated memory.
-/
namespace AbiLean.AliasCertificate
open AliasFiles AliasModel AliasLink AliasExecution
open AliasPlacement (Install)
open DataPlacement (Bases)
open PagePlacement (Placed)
open PageModel (Mode normal modes)
open RelayFiles (File)
open RelayPatch (Request Write)
open NeededMachine (result)
open AliasContract (Keeps)

def Stops (u : Base) (d : Data) (ws : List Write) (r : Request) : Prop :=
  let w := world u (some d)
  NeededLink.AllFiles w.app w.libs ∧ RelayLink.Versions w ∧
    ∃ pre post, w.requests (schedule u) = pre ++ r :: post ∧
      RelayPatch.Plan w.targets pre ws ∧ RelayPatch.Missing w.targets r

theorem stops_iff (u : Base) (d : Data) (ws : List Write) (r : Request) :
    Stops u d ws r ↔ RelayLink.link (world u (some d)) (schedule u) = .symbol ws r := by
  rw [RelayLink.symbol_iff,RelayPatch.error_iff]
  rfl

inductive Execution (h : Host) (c : Option File) (m : Mode) (b : Bases) : Event → Prop
  | absent {u} (base : Primary h u) (gone : c = none)
      (bad : RelayLink.Failure (world u none) .dependency) : Execution h c m b .dependency
  | version {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bad : RelayLink.Failure (world u (some d)) .versionAdmission) : Execution h c m b .version
  | peer {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bad : Stops u d [] ⟨some u.second,u.b.request⟩) : Execution h c m b .missingPeer
  | slot {u f d} (base : Primary h u) (present : c = some f) (file : Supplied u f d)
      (bad : Stops u d [prior u d] ⟨some u.first,u.a.request⟩) : Execution h c m b .missingSlot
  | runs {e} (run : Runs h c m b e) : Execution h c m b e

def Installed (h : Host) (c : Option File) (b : Bases) :=
  ∃ u f d ps, Primary h u ∧ c = some f ∧ Supplied u f d ∧ Install u d b ps

def Possible (h : Host) (c : Option File) (e : Event) :=
  ∃ b m, Placed b ∧ Execution h c m b e

variable {h : Host} {old c : Option File} {before m : Mode} {e : Event} {a b : Bases}
  {x y s : Nat}

theorem projection (ok : Placed b) : Execution h c m b e ↔ Seen h c m e := by
  constructor
  · intro run
    cases run with
    | absent host gone failed => exact .absent host gone failed
    | version host present file bad => exact .version host present file bad
    | peer host present file bad => exact .peer host present file ((stops_iff ..).mp bad)
    | slot host present file bad => exact .slot host present file ((stops_iff ..).mp bad)
    | runs run => exact ((runs_iff ok).mp run).1
  · intro seen
    cases seen with
    | absent host gone failed => exact .absent host gone failed
    | version host present file bad => exact .version host present file bad
    | peer host present file bad => exact .peer host present file ((stops_iff ..).mpr bad)
    | slot host present file bad => exact .slot host present file ((stops_iff ..).mpr bad)
    | ran base present file bound access =>
      exact .runs ((runs_iff ok).mpr ⟨.ran base present file bound access,by cases access <;> exact id⟩)

theorem coverage (ok : Placed b) (m : Mode) :
    Domain h c ↔ ∃ e, Execution h c m b e ∧ ∀ t, Execution h c m b t → e = t := by
  constructor
  · intro dom
    obtain ⟨_,obs⟩ := dom.total m
    exact ⟨_,(projection ok).mpr obs,fun _ hit => obs.unique ((projection ok).mp hit)⟩
  · rintro ⟨_,obs,_⟩
    exact ((projection ok).mp obs).domain

theorem binding (ok : Placed b) (run : Execution h c m b e) :
    ¬ Installed h c b ↔ Rejected e := by
  have seen := (projection ok).mp run
  constructor
  · intro fail
    cases seen with
    | ran base present file bound _ =>
      exact False.elim (fail ⟨_,_,_,_,base,present,file,
        (AliasPlacement.install_iff base file).mpr ⟨bound,.refl _⟩⟩)
    | _ => trivial
  · rintro bad ⟨_,_,_,_,base,present,file,install⟩
    obtain ⟨_,access⟩ := total file m
    have link := ((AliasPlacement.install_iff base file).mp install).1
    cases seen.unique (.ran base present file link access)
    cases access <;> exact bad

theorem possible_iff : Possible h c e ↔ AliasModes.May h c e := by
  obtain ⟨b,ok⟩ := PagePlacement.possible
  exact ⟨fun ⟨_,m,placed,run⟩ => ⟨m,((projection placed).mp run).checked⟩,
    fun ⟨m,obs⟩ => ⟨b,m,ok,(projection ok).mpr (inspect_iff.mp obs)⟩⟩

theorem inclusion_loss (dom : Domain h c) :
    ¬ (∀ ev, Possible h old ev → Possible h c ev) ↔
      ∃ t ∈ modes, AliasModes.Lost h old c t := by
  simp only [possible_iff]
  exact AliasModes.loss dom

theorem equivalence :
    (∀ e, Possible h old e ↔ Possible h c e) ↔
      ∀ m ∈ modes, inspect h old m = inspect h c m := by
  simp only [possible_iff]
  rw [← AliasModes.same_modes_iff]
  exact ⟨fun eq => ⟨fun t => (eq t).mp,fun t => (eq t).mpr⟩,
    fun ⟨ab,ba⟩ t => ⟨ab t,ba t⟩⟩

theorem previous (p : Placed a) (run : Runs h old before a (.returned x y s)) :
    Keeps h old normal x y ∧ s = result x y % 256 := by
  have obs := ((runs_iff p).mp run).1
  cases obs with
  | ran base present file bound access =>
    cases access with
    | returned _ _ left _ right =>
      exact ⟨.ran base present file bound (.returned rfl
        (by intro i _; simp [PageModel.policy,normal]) left
        (by intro i _; simp [PageModel.policy,normal]) right),rfl⟩

theorem pair_loss (p : Placed a) (q : Placed b) (run : Runs h old before a (.returned x y s))
    (dom : Domain h c) :
    ¬ Runs h c m b (.returned x y s) ↔
      ∃ k ∈ AliasContract.catalog, AliasContract.Witness h old c m k ∧
        ∀ l, AliasContract.Witness h old c m l → k = l := by
  obtain ⟨working,rfl⟩ := previous p run
  rw [runs_iff q,and_iff_left (show ¬ Rejected (.returned x y _) from id)]
  refine (AliasContract.loss working dom).trans ?_
  exact ⟨fun ⟨k,mem,w⟩ => ⟨k,mem,w,fun _ => AliasContract.unique working dom w⟩,
    fun ⟨k,mem,w,_⟩ => ⟨k,mem,w⟩⟩

theorem exit_loss (p : Placed a) (q : Placed b) (run : Runs h old before a (.returned x y s))
    (dom : Domain h c) :
    ¬ (∃ z v, Runs h c m b (.returned z v s)) ↔
      ∃ k ∈ AliasExit.catalog, AliasExit.Witness h old c m k ∧
        ∀ l, AliasExit.Witness h old c m l → k = l := by
  obtain ⟨working,rfl⟩ := previous p run
  simp only [runs_iff q,Rejected,not_false_eq_true,and_true]
  refine (AliasExit.loss working dom).trans ?_
  exact ⟨fun ⟨k,mem,w⟩ => ⟨k,mem,w,fun _ => AliasExit.unique working dom w⟩,
    fun ⟨k,mem,w,_⟩ => ⟨k,mem,w⟩⟩

open AliasReach (Realized Seed)

theorem all_statuses {p q} (seed : Seed h p q) :
    (∃ x y, Realized h p q x y ∧ result x y % 256 = s) ↔ s < 256 := by
  constructor
  · rintro ⟨_,_,_,rfl⟩
    exact Nat.mod_lt _ (by decide)
  · intro lt
    obtain ⟨x,y,joint,eq⟩ := AliasExit.all_exits p q lt
    exact ⟨x,y,seed.realize joint,eq⟩

/-- Can one return compensate for the other? This requires changing
both low parts that affect the exit byte. -/
theorem cancellation_iff {p q} (seed : Seed h p q) (lt : s < 256) :
    (∃ x y z v, Realized h p q x y ∧ Realized h p q z v ∧
      x % 16 ≠ z % 16 ∧ y % 256 ≠ v % 256 ∧
      result x y % 256 = s ∧ result z v % 256 = s) ↔ p ≠ q := by
  constructor
  · rintro ⟨x,y,z,v,a,b,_,diff,eq,eq'⟩ rfl
    have aa := (AliasReach.reachable_iff seed).mp a
    have bb := (AliasReach.reachable_iff seed).mp b
    have same := (AliasExit.same_address_iff aa bb).mp (eq.trans eq'.symm)
    exact diff (by rwa [← (AliasBytes.same.mp aa).2,← (AliasBytes.same.mp bb).2])
  · intro ne
    obtain ⟨x,y,z,v,a,b,dx,dy,eq,eq'⟩ := AliasExit.cancellation ne lt
    exact ⟨x,y,z,v,seed.realize a,seed.realize b,dx,dy,eq,eq'⟩

end AbiLean.AliasCertificate
