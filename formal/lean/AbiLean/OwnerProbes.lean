/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OwnerSearch
import AbiLean.AliasProbes

/-!
# Recovering owner reports under every page policy

A route retains both provider choices and both starting offsets. The
normal report therefore suffices to reconstruct any fault. If the route
is hidden, a second observation with page four protected locates the
first crossing. Unsupported inputs stay unsupported under all policies.
-/
namespace AbiLean.OwnerProbes
open OwnerModel (Report Route Demand Offer inspect run)
open OwnerPath (Search)
open AliasFiles (Host)
open AliasModel (Event Rejected)
open AliasProbes (boundary)
open PageModel (Mode normal)
open RelayFiles (File)

abbrev Trace := Mode → Option Report

inductive Shape : Trace → Prop
  | unsupported : Shape (fun _ => none)
  | denied (e : Event) (bad : Rejected e) : Shape (fun _ => some ⟨none,e⟩)
  | linked (s : Route) (x y : Nat) : Shape (fun m => some ⟨some s,run s x y m⟩)

private theorem resolve (r : Demand) (d t : Offer) (a z : Bool) :
    Shape (fun m => some (OwnerModel.resolve r d t a z m)) := by
  unfold OwnerModel.resolve
  split
  · exact .denied _ trivial
  split
  · exact .denied _ trivial
  split
  · exact .denied _ trivial
  exact .linked _ _ _

private theorem evaluate (r : Demand) (d t : Option Offer) :
    Shape (OwnerModel.evaluate r d t) := by
  change Shape (fun m => OwnerModel.evaluate r d t m)
  cases t <;> cases d <;> simp only [OwnerModel.evaluate]
  all_goals repeat' first | exact Shape.denied _ trivial | exact Shape.unsupported |
    exact resolve _ _ _ _ _ | split

theorem classify (h : Host) (c pre : Option File) : Shape (inspect h c pre) := by
  change Shape (fun m => inspect h c pre m)
  cases a : OwnerModel.demand h <;> cases b : OwnerModel.offerOpt c <;>
    cases z : OwnerModel.offerOpt pre <;> simp [inspect,bind,a,b,z] <;>
    first | exact .unsupported | exact evaluate _ _ _

theorem classify_path (h : Host) (s : Search) (pre : Option File) :
    Shape (OwnerSearch.inspect h s pre) := by
  change Shape (fun m => OwnerSearch.inspect h s pre m)
  cases a : OwnerModel.demand h <;> simp [OwnerSearch.inspect,bind,a]
  · exact .unsupported
  · exact classify _ _ _

variable {f g : Trace}

def predict (a : Option Report) (m : Mode) : Option Report :=
  match a with
  | some ⟨some s,.returned x y _⟩ => some ⟨some s,run s x y m⟩
  | other => other

theorem reconstruct (hf : Shape f) (m : Mode) : f m = predict (f normal) m := by
  cases hf <;> rfl

theorem one_iff (hf : Shape f) (hg : Shape g) :
    (∀ m, f m = g m) ↔ f normal = g normal := by
  refine ⟨fun eq => eq _,fun eq m => ?_⟩
  rw [reconstruct hf,reconstruct hg,eq]

def events (f : Trace) (m : Mode) := (f m).map Report.event

def predictEvents (a b : Option Event) (m : Mode) : Option Event := do
  return AliasProbes.predict (← a) (← b) m

theorem recover (hf : Shape f) (m : Mode) :
    events f m = predictEvents (events f normal) (events f boundary) m := by
  cases hf with
  | unsupported => rfl
  | denied e bad =>
    obtain ⟨s,d⟩ := m
    cases s <;> cases d <;> cases e <;> first | rfl | cases bad
  | linked s x y =>
    obtain ⟨slot,d⟩ := m
    cases slot <;> cases d
    all_goals first | rfl |
      by_cases a : s.p+4 ≤ 12288 <;> by_cases b : s.q+4 ≤ 12288 <;>
        simp [events,run,normal,boundary,predictEvents,AliasProbes.predict,
          AliasProbes.reason,a,b,AliasModel.success]

theorem two_iff (hf : Shape f) (hg : Shape g) :
    (∀ m, events f m = events g m) ↔
      events f normal = events g normal ∧ events f boundary = events g boundary := by
  refine ⟨fun eq => ⟨eq _,eq _⟩,fun ⟨a,b⟩ m => ?_⟩
  rw [recover hf,recover hg,a,b]

/-- MAY inclusion, keeping the unsupported marker separate from failures.
The new installation may choose a different mode to reproduce an event. -/
def Includes (f g : Trace) := ∀ m, ∃ n, events f m = events g n

def replay : Option Event → Mode
  | none => normal
  | some e => AliasModes.replay e

private theorem canonical (hf : Shape f) (m : Mode) :
    events f (replay (events f m)) = events f m := by
  cases hf with
  | unsupported | denied => rfl
  | linked s x y =>
    obtain ⟨slot,d⟩ := m
    cases slot <;> cases d
    all_goals first | rfl |
      by_cases a : s.p+4 ≤ 12288 <;> by_cases b : s.q+4 ≤ 12288 <;>
        simp [events,run,replay,AliasModes.replay,normal,a,b,AliasModel.success]

private theorem normal_form (hf : Shape f) : replay (events f normal) = normal := by
  cases hf with
  | unsupported | linked => rfl
  | denied e bad => cases e <;> first | rfl | cases bad

private theorem blocked (hf : Shape f) :
    events f boundary = events f normal ∨ replay (events f boundary) = boundary := by
  cases hf with
  | unsupported | denied => exact .inl rfl
  | linked s x y =>
    by_cases a : s.p+4 ≤ 12288 <;> by_cases b : s.q+4 ≤ 12288 <;>
      simp [events,run,replay,AliasModes.replay,normal,boundary,a,b]

private theorem matching (hg : Shape g) (inc : Includes f g) (m : Mode) :
    events f m = events g (replay (events f m)) := by
  obtain ⟨n,eq⟩ := inc m
  rw [eq,canonical hg]

/-- A slot denial is independent of page four. -/
private theorem slot (hf : Shape f) {m : Mode} (r : PageRead.Denial)
    (hit : m.slot = some r) :
    events f m = (events f normal).map (fun e => AliasProbes.predict e e m) := by
  cases hf with
  | unsupported => rfl
  | denied e bad =>
    obtain ⟨s,d⟩ := m
    cases s <;> cases d <;> cases e <;> first | rfl | cases bad
  | linked s x y =>
    obtain ⟨t,d⟩ := m
    change t = _ at hit
    cases hit
    rfl

private theorem clear (hf : Shape f) (eq : events f boundary = events f normal)
    {m : Mode} (ok : m.slot = none) : events f m = events f normal := by
  cases hf with
  | unsupported | denied => rfl
  | linked s x y =>
    cases d : m.data
    · simp [events,run,ok,d,normal]
    · by_cases a : s.p+4 ≤ 12288 <;> by_cases b : s.q+4 ≤ 12288 <;>
        simp [events,run,ok,d,normal,boundary,a,b,AliasModel.success] at eq ⊢

theorem includes_iff (hf : Shape f) (hg : Shape g) :
    Includes f g ↔ events f normal = events g normal ∧
      (events f boundary = events f normal ∨ events f boundary = events g boundary) := by
  constructor
  · intro inc
    have a := matching hg inc normal
    rw [normal_form hf] at a
    refine ⟨a,?_⟩
    rcases blocked hf with eq|eq
    · exact .inl eq
    · exact .inr (by simpa only [eq] using matching hg inc boundary)
  · rintro ⟨a,b|b⟩ m
    · cases hit : m.slot with
      | none => exact ⟨normal,(clear hf b hit).trans a⟩
      | some r => exact ⟨m,by rw [slot hf r hit,slot hg r hit,a]⟩
    · exact ⟨m,(two_iff hf hg).mpr ⟨a,b⟩ m⟩

theorem same_iff (hf : Shape f) (hg : Shape g) :
    (Includes f g ∧ Includes g f) ↔
      events f normal = events g normal ∧ events f boundary = events g boundary := by
  rw [includes_iff hf hg,includes_iff hg hf]
  constructor
  · rintro ⟨⟨a,b|b⟩,_,c|c⟩
    · exact ⟨a,b.trans (a.trans c.symm)⟩
    · exact ⟨a,c.symm⟩
    all_goals exact ⟨a,b⟩
  · rintro ⟨a,b⟩
    exact ⟨⟨a,.inr b⟩,a.symm,.inr b.symm⟩

/-! A probe set separates complete mode tables. This is stronger than
checking marginal outcomes, since a single permutation must reproduce
the entire table. -/

variable {α : Type} {view : Option Report → α} {ms : List Mode}
  {h h' : Host} {s t : Search} {pre post : Option File}

def Separates (view : Option Report → α) (ms : List Mode) :=
  ∀ ⦃f g : Trace⦄, Shape f → Shape g →
    ((∀ m, view (f m) = view (g m)) ↔ ∀ m ∈ ms, view (f m) = view (g m))

def hide (r : Option Report) := r.map Report.event

theorem one : Separates id [normal] := by
  intro f g hf hg
  simpa using one_iff hf hg

theorem two : Separates hide [normal,boundary] := by
  intro f g hf hg
  simpa [hide,events] using two_iff hf hg

/-- The lower bound uses only three linked tables. The first two have
equal open-page returns but different crossings. The last two have the
same crossing but different returns. No raw-file realizability is needed
for this statement about the abstract shapes. -/
theorem minimum (sep : Separates hide ms) : 2 ≤ ms.length := by
  let p : Route := ⟨false,false,8208,8224⟩
  let q : Route := ⟨false,false,12288,8224⟩
  let a := Shape.linked p 7 11
  let b := Shape.linked q 7 11
  let c := Shape.linked q 8 11
  cases ms with
  | nil => cases (sep a b).mpr (by simp) boundary
  | cons m ms =>
    cases ms with
    | cons => simp
    | nil =>
      obtain ⟨s,d⟩ := m
      cases s <;> cases d
      · cases (sep a b).mpr (fun m h => by cases List.mem_singleton.mp h; rfl) boundary
      all_goals cases (sep b c).mpr (fun m h => by cases List.mem_singleton.mp h; rfl) normal

theorem minimum_full (sep : Separates id ms) : 1 ≤ ms.length := by
  cases ms with
  | nil =>
    cases (sep .unsupported (.denied .dependency trivial)).mpr (by simp) normal
  | cons => simp

def path (h : Host) (s : Search) (pre : Option File) (ds : List Nat) : Trace :=
  OwnerSearch.inspect h {s with order := ds} pre

def sample (view : Option Report → α) (ms : List Mode) (f : Trace) :=
  ms.map (fun m => view (f m))

theorem separates_iff (sep : Separates view ms) (hf : Shape f) (hg : Shape g) :
    (∀ m, view (f m) = view (g m)) ↔ sample view ms f = sample view ms g :=
  (sep hf hg).trans List.map_inj_left.symm

def RowsInclude (view : Option Report → α) (h : Host) (s : Search) (pre : Option File)
    (h' : Host) (t : Search) (post : Option File) :=
  ∀ ds, ds.Perm s.order → ∃ es, es.Perm t.order ∧
    ∀ m, view (path h s pre ds m) = view (path h' t post es m)

private def distinct [DecidableEq α] : List α → List α
  | [] => []
  | a::xs =>
    let ys := distinct xs
    if a ∈ ys then ys else a::ys

private theorem nodup [DecidableEq α] (xs : List α) : (distinct xs).Nodup := by
  induction xs with
  | nil => simp [distinct]
  | cons a xs ih =>
    by_cases hit : a ∈ distinct xs <;> simp [distinct,hit,ih]

private theorem mem_distinct [DecidableEq α] (x : α) (xs : List α) :
    x ∈ distinct xs ↔ x ∈ xs := by
  induction xs with
  | nil => simp [distinct]
  | cons a xs ih =>
    by_cases hit : a ∈ distinct xs
    · simp only [distinct,if_pos hit,List.mem_cons]
      exact ⟨fun h => .inr (ih.mp h),fun h => h.elim (fun e => e.symm ▸ hit) ih.mpr⟩
    · simp [distinct,hit,ih]

variable [DecidableEq α]

def signatures (view : Option Report → α) (ms : List Mode) (h : Host) (s : Search)
    (pre : Option File) : List (List α) :=
  distinct ((OwnerSearch.outcomes h s pre ms).map (List.map view))

theorem mem_iff {xs : List α} :
    xs ∈ signatures view ms h s pre ↔
      ∃ ds, ds.Perm s.order ∧ sample view ms (path h s pre ds) = xs := by
  rw [signatures,mem_distinct,List.mem_map]
  simp only [OwnerSearch.mem_iff,OwnerSearch.PossibleRow]
  constructor
  · rintro ⟨_,⟨ds,perm,rfl⟩,rfl⟩
    exact ⟨ds,perm,by rw [OwnerSearch.row,List.map_map]; rfl⟩
  · rintro ⟨ds,perm,rfl⟩
    exact ⟨_,⟨ds,perm,rfl⟩,by rw [OwnerSearch.row,List.map_map]; rfl⟩

theorem bound (view : Option Report → α) (ms : List Mode) (h : Host) (s : Search)
    (pre : Option File) : (signatures view ms h s pre).length ≤ max 1 s.order.length := by
  let xs := (OwnerSearch.outcomes h s pre ms).map (List.map view)
  have le := FiniteViews.cardinality (nodup xs) (ws := xs)
    (fun _ hit => (mem_distinct _ _).mp hit)
  exact Nat.le_trans le (by rw [show xs = _ from rfl,List.length_map]; exact OwnerSearch.bound _ _ _ _)

theorem inclusion_iff (sep : Separates view ms) :
    RowsInclude view h s pre h' t post ↔
      signatures view ms h s pre ⊆ signatures view ms h' t post := by
  constructor
  · intro inc xs hit
    obtain ⟨ds,perm,rfl⟩ := mem_iff.mp hit
    obtain ⟨es,other,equal⟩ := inc ds perm
    exact mem_iff.mpr ⟨es,other,(separates_iff sep (classify_path _ _ _)
      (classify_path _ _ _)).mp (fun m => (equal m).symm)⟩
  · intro sub ds perm
    obtain ⟨es,other,equal⟩ := mem_iff.mp (sub (mem_iff.mpr ⟨ds,perm,rfl⟩))
    exact ⟨es,other,(separates_iff sep (classify_path _ _ _) (classify_path _ _ _)).mpr equal.symm⟩

theorem rows_iff :
    RowsInclude id h s pre h' t post ↔
      signatures id [normal] h s pre ⊆ signatures id [normal] h' t post :=
  inclusion_iff one

theorem event_rows_iff :
    RowsInclude hide h s pre h' t post ↔ signatures hide [normal,boundary] h s pre ⊆
      signatures hide [normal,boundary] h' t post :=
  inclusion_iff two

instance (h h' : Host) (s t : Search) (pre post : Option File) :
    Decidable (RowsInclude id h s pre h' t post) :=
  decidable_of_iff _ rows_iff.symm

instance (h h' : Host) (s t : Search) (pre post : Option File) :
    Decidable (RowsInclude hide h s pre h' t post) :=
  decidable_of_iff _ event_rows_iff.symm

/-- A suite consists of actual permutations. Each original order must
agree with one representative on all policies simultaneously. -/
def Covers (view : Option Report → α) (h : Host) (s : Search) (pre : Option File)
    (suite : List (List Nat)) :=
  (∀ ds ∈ suite, ds.Perm s.order) ∧
  ∀ ds, ds.Perm s.order → ∃ es ∈ suite,
    ∀ m, view (path h s pre ds m) = view (path h s pre es m)

theorem lower (sep : Separates view ms) {suite : List (List Nat)}
    (cover : Covers view h s pre suite) :
    (signatures view ms h s pre).length ≤ suite.length := by
  let key := fun ds => sample view ms (path h s pre ds)
  suffices (signatures view ms h s pre).length ≤ (suite.map key).length by
    simpa only [List.length_map] using this
  apply FiniteViews.cardinality (nodup _)
  intro xs hit
  obtain ⟨ds,perm,rfl⟩ := mem_iff.mp hit
  obtain ⟨es,mem,eq⟩ := cover.2 ds perm
  exact List.mem_map.mpr ⟨es,mem,((separates_iff sep (classify_path _ _ _)
    (classify_path _ _ _)).mp eq).symm⟩

theorem exact_minimum (sep : Separates view ms) (h : Host) (s : Search) (pre : Option File) :
    (∃ suite, Covers view h s pre suite ∧
      suite.length = (signatures view ms h s pre).length) ∧
    ∀ suite, Covers view h s pre suite →
      (signatures view ms h s pre).length ≤ suite.length := by
  let seen := fun ds xs => sample view ms (path h s pre ds) = xs
  obtain ⟨suite,le,sub,full⟩ := FiniteViews.choose_views seen
    (fun ds => ds.Perm s.order) (signatures view ms h s pre)
  have cover : Covers view h s pre suite := by
    refine ⟨sub,fun ds perm => ?_⟩
    obtain ⟨es,mem,eq⟩ := full _ (mem_iff.mpr ⟨ds,perm,rfl⟩) ⟨ds,perm,rfl⟩
    exact ⟨es,mem,(separates_iff sep (classify_path _ _ _) (classify_path _ _ _)).mpr eq.symm⟩
  exact ⟨⟨suite,cover,Nat.le_antisymm le (lower sep cover)⟩,fun _ => lower sep⟩

end AbiLean.OwnerProbes
