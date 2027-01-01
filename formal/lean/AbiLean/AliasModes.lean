/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasAgreement
import AbiLean.PageModes

/-!
# Two ordered readers under all page policies

A slot denial stops the first call. Otherwise the earliest operand
touching page four determines any fault. If the second call fails,
the observation includes the first returned word. One policy applies
to both calls and both words come from the same image.
-/
namespace AbiLean.AliasModes
open AliasFiles (Host Base Data Primary Supplied)
open AliasModel (Domain Event Access Rejected success reads evaluate inspect)
open PageModel (Mode modes normal policy)
open PageModes (normalize)
open PageRead (Denial First Allowed)
open PageImage (byte)
open DataMemory (load)
open RelayFiles (File)

abbrev Matches (u : Base) (d : Data) : Prop :=
  u.a.requirement.version ∈ d.lib.versions ∧
  u.b.request.key = d.peer.key ∧ u.a.request.key = d.slot.key

abbrev Clear (d : Data) := d.p+4 ≤ 12288 ∧ d.q+4 ≤ 12288

def slot (r : Denial) : Event := .first 7 8192 0 r

def operand (d : Data) (x : Nat) (r : Denial) : Event :=
  if d.p+4 ≤ 12288 then
    let k := 12288 - d.q
    .second x 10 (d.q+k) k r
  else
    let k := 12288 - d.p
    .first 10 (d.p+k) k r

def observation (d : Data) (x y : Nat) (m : Mode) : Event :=
  match m.slot,m.data with
  | some r,_ => slot r
  | none,none => success x y
  | none,some r => if Clear d then success x y else operand d x r

def outcomes (d : Data) (x y : Nat) : List Event :=
  if Clear d then [success x y,slot .protectedPage,slot .unmapped]
  else [success x y,operand d x .protectedPage,operand d x .unmapped,
    slot .protectedPage,slot .unmapped]

def May (h : Host) (c : Option File) (e : Event) := ∃ m, inspect h c m = some e

def Exact (h : Host) (c : Option File) (es : List Event) :=
  es.Nodup ∧ ∀ e, e ∈ es ↔ May h c e

variable {h : Host} {u : Base} {d : Data} {f : File} {c old : Option File}
  {m : Mode} {x y p : Nat} {r : Denial} {e t : Event}

private theorem first (lo : 8208 ≤ p) (hi : p+4 ≤ 16384)
    (opened : m.slot = none) (denied : m.data = some r) (touch : ¬ p+4 ≤ 12288) :
    First (policy m 0) p 4 (12288-p) r := by
  refine ⟨by omega,?_,?_⟩
  · intro j lt
    rw [policy,if_pos (by omega),opened]
  · rw [policy,if_neg (by omega),if_pos (by omega),denied]

private theorem allow (lo : 8208 ≤ p) (hi : p+4 ≤ 12288) (opened : m.slot = none) :
    Allowed (policy m 0) p 4 := by
  intro j lt
  rw [policy,if_pos (by omega),opened]

theorem access (file : Supplied u f d) (left : load (byte d.img) d.p 4 = some x)
    (right : load (byte d.img) d.q 4 = some y) (m : Mode) :
    Access d m (observation d x y m) := by
  obtain ⟨lp,hp,lq,hq⟩ := file.bounds
  unfold observation
  cases opened : m.slot with
  | some r => exact .slot opened
  | none =>
    cases mode : m.data with
    | none =>
      have all (a : Nat) : Allowed (policy m 0) a 4 := by
        intro j _
        simp [policy,opened,mode]
      exact .returned opened (all _) left (all _) right
    | some r =>
      by_cases before : d.p+4 ≤ 12288
      · have pass := allow lp before opened
        by_cases after : d.q+4 ≤ 12288
        · simpa [Clear,before,after] using
            (Access.returned opened pass left (allow lq after opened) right)
        · simpa [Clear,before,after,operand] using
            (Access.second opened pass left (first lq hq opened mode after))
      · simpa [Clear,before,operand] using
          (Access.first (d := d) opened (first lp hp opened mode before))

theorem reads_iff (file : Supplied u f d) :
    reads d m = some e ↔ Access d m e := by
  constructor
  · intro got
    obtain ⟨x,left⟩ := PageRead.load_exists file.left
    obtain ⟨y,right⟩ := PageRead.load_exists file.right
    have a := access file left right m
    cases Option.some.inj ((Access.checked file a).symm.trans got)
    exact a
  · exact Access.checked file

private theorem present (base : Primary h u) (file : Supplied u f d) :
    inspect h (some f) m = evaluate u d m := by
  simp [inspect,bind,AliasFiles.parseBase_iff.mpr base,AliasFiles.parseData_iff.mpr file]

theorem observed (base : Primary h u) (file : Supplied u f d) (ok : Matches u d)
    (left : load (byte d.img) d.p 4 = some x) (right : load (byte d.img) d.q 4 = some y)
    (m : Mode) : inspect h (some f) m = some (observation d x y m) := by
  obtain ⟨version,peer,key⟩ := ok
  simpa [present base file,evaluate,version,peer,key] using Access.checked file (access file left right m)

theorem inspect_normalize (h : Host) (c : Option File) (m : Mode) :
    inspect h c (normalize m) = inspect h c m := by
  have same (u : Base) (d : Data) : evaluate u d (normalize m) = evaluate u d m := by
    cases closed : m.slot <;> simp [evaluate,reads,normalize,closed]
  simp only [inspect,same]

theorem may_modes : May h c e ↔ ∃ m ∈ modes, inspect h c m = some e := by
  constructor
  · rintro ⟨m,seen⟩
    exact ⟨normalize m,PageModes.member _,(inspect_normalize h c m).trans seen⟩
  · exact fun ⟨m,_,seen⟩ => ⟨m,seen⟩

theorem normalized :
    PageModes.choices.length = 9 ∧ modes.length = 5 ∧
    ∀ m ∈ PageModes.choices, normalize m ∈ modes ∧
      ∀ h c, inspect h c (normalize m) = inspect h c m :=
  ⟨PageModes.exhaustive.1,PageModes.representatives.1,
    fun m _ => ⟨PageModes.member m,fun h c => inspect_normalize h c m⟩⟩

theorem outcomes_length (d : Data) (x y : Nat) :
    (outcomes d x y).length = if Clear d then 3 else 5 := by
  unfold outcomes
  split <;> rfl

theorem distinct (d : Data) (x y : Nat) : (outcomes d x y).Nodup := by
  unfold outcomes
  split
  · simp [success,slot]
  · by_cases left : d.p+4 ≤ 12288 <;> simp [success,slot,operand,left]

theorem exact_of (seen : ∀ m, inspect h c m = some (observation d x y m)) :
    Exact h c (outcomes d x y) := by
  refine ⟨distinct _ _ _,fun e => ?_⟩
  rw [may_modes]
  by_cases safe : Clear d
  · simp [outcomes,modes,seen,observation,normal,if_pos safe,eq_comm]
  · simp [outcomes,modes,seen,observation,normal,if_neg safe,eq_comm]

theorem linked (base : Primary h u) (file : Supplied u f d) (ok : Matches u d) :
    ∃ x y, inspect h (some f) normal = some (success x y) ∧
      Exact h (some f) (outcomes d x y) := by
  obtain ⟨x,left⟩ := PageRead.load_exists file.left
  obtain ⟨y,right⟩ := PageRead.load_exists file.right
  have seen := observed base file ok left right
  exact ⟨x,y,seen normal,exact_of seen⟩

theorem classify (dom : Domain h c) :
    (∃ e, Rejected e ∧ ∀ m, inspect h c m = some e) ∨
    ∃ u f d x y, Primary h u ∧ c = some f ∧ Supplied u f d ∧ Matches u d ∧
      load (byte d.img) d.p 4 = some x ∧ load (byte d.img) d.q 4 = some y ∧
      ∀ m, inspect h c m = some (observation d x y m) := by
  obtain ⟨u,base,files⟩ := dom
  cases c with
  | none =>
    exact .inl ⟨.dependency,trivial,by
      intro m
      simp [inspect,bind,AliasFiles.parseBase_iff.mpr base]⟩
  | some f =>
    obtain ⟨d,file⟩ := files f rfl
    by_cases v : u.a.requirement.version ∈ d.lib.versions
    · by_cases peer : u.b.request.key = d.peer.key
      · by_cases key : u.a.request.key = d.slot.key
        · obtain ⟨x,left⟩ := PageRead.load_exists file.left
          obtain ⟨y,right⟩ := PageRead.load_exists file.right
          have ok : Matches u d := ⟨v,peer,key⟩
          exact .inr ⟨u,f,d,x,y,base,rfl,file,ok,left,right,observed base file ok left right⟩
        · exact .inl ⟨.missingSlot,trivial,by
            intro m; simp [present base file,evaluate,v,peer,key]⟩
      · exact .inl ⟨.missingPeer,trivial,by intro m; simp [present base file,evaluate,v,peer]⟩
    · exact .inl ⟨.version,trivial,by intro m; simp [present base file,evaluate,v]⟩

theorem total (dom : Domain h c) (m : Mode) : ∃ e, inspect h c m = some e := by
  rcases classify dom with ⟨e,_,seen⟩ | ⟨_,_,_,_,_,_,_,_,_,_,_,seen⟩ <;> exact ⟨_,seen m⟩

theorem counts (dom : Domain h c) :
    ∃ es, Exact h c es ∧ (es.length = 1 ∨ es.length = 3 ∨ es.length = 5) := by
  rcases classify dom with ⟨e,_,seen⟩ | ⟨_,_,d,x,y,_,_,_,_,_,_,seen⟩
  · refine ⟨[e],⟨by simp,fun t => ?_⟩,Or.inl rfl⟩
    rw [List.mem_singleton]
    exact ⟨fun eq => ⟨normal,by rw [seen,eq]⟩,
      fun ⟨m,obs⟩ => Option.some.inj (obs.symm.trans (seen m))⟩
  · refine ⟨_,exact_of seen,?_⟩
    rw [outcomes_length]
    split <;> simp

theorem minimum {es : List Event} (all : Exact h c es) {ms : List Mode}
    (full : ∀ e, May h c e → ∃ m ∈ ms, inspect h c m = some e) :
    es.length ≤ ms.length := by
  have fit : es.length ≤ (ms.filterMap (inspect h c)).length := by
    apply FiniteViews.cardinality all.1
    intro e mem
    exact List.mem_filterMap.mpr (full e ((all.2 e).mp mem))
  exact Nat.le_trans fit (List.length_filterMap_le _ _)

theorem domain_of (obs : inspect h c m = some e) : Domain h c :=
  AliasModel.domain_iff.mpr ⟨_,obs⟩

/-- A fault's site determines which page to deny. The normal mode
reproduces every successful return and every installation failure. -/
def replay : Event → Mode
  | .first pc _ _ r => if pc = 7 then ⟨some r,none⟩ else ⟨none,some r⟩
  | .second _ _ _ _ r => ⟨none,some r⟩
  | _ => normal

theorem member (e : Event) : replay e ∈ modes := by
  cases e with
  | first pc _ _ r => by_cases eq : pc = 7 <;> cases r <;> simp [replay,eq,modes]
  | second _ _ _ _ r => cases r <;> simp [replay,modes]
  | _ => simp [replay,modes]

theorem canonical (obs : inspect h c m = some e) :
    (replay e = normal ∧ inspect h c normal = some e) ∨ replay e = normalize m := by
  rcases classify (domain_of obs) with ⟨t,bad,seen⟩ | ⟨_,_,d,x,y,_,_,_,_,_,_,seen⟩
  · cases Option.some.inj ((seen m).symm.trans obs)
    left
    refine ⟨?_,seen normal⟩
    cases e <;> first | rfl | cases bad
  · cases Option.some.inj ((seen m).symm.trans obs)
    obtain ⟨s,a⟩ := m
    cases s with
    | some why => exact .inr rfl
    | none =>
      cases a with
      | none => exact .inr rfl
      | some why =>
        by_cases safe : Clear d
        · left
          simp [observation,if_pos safe,seen,normal,success,replay]
        · right
          by_cases early : d.p+4 ≤ 12288 <;>
            simp [observation,if_neg safe,operand,early,replay,normalize]

theorem may_iff : May h c e ↔ inspect h c (replay e) = some e := by
  constructor
  · rintro ⟨m,obs⟩
    rcases canonical obs with ⟨eq,seen⟩ | eq
    · rw [eq,seen]
    · rw [eq,inspect_normalize,obs]
  · exact fun obs => ⟨_,obs⟩

theorem exact_minimum {es : List Event} (all : Exact h c es) :
    (∃ ms : List Mode, ms.length = es.length ∧ (∀ m ∈ ms, m ∈ modes) ∧
      ∀ e, May h c e → ∃ m ∈ ms, inspect h c m = some e) ∧
    ∀ ms : List Mode, (∀ e, May h c e → ∃ m ∈ ms, inspect h c m = some e) →
      es.length ≤ ms.length := by
  refine ⟨⟨es.map replay,List.length_map _ _,?_,?_⟩,fun _ => minimum all⟩
  · intro m hit
    obtain ⟨e,_,rfl⟩ := List.mem_map.mp hit
    exact member e
  · intro e may
    exact ⟨replay e,List.mem_map.mpr ⟨e,(all.2 e).mpr may,rfl⟩,may_iff.mp may⟩

def Includes (h : Host) (old c : Option File) :=
  ∀ e, May h old e → May h c e

def Lost (h : Host) (old c : Option File) (m : Mode) :=
  ∃ e t, inspect h old m = some e ∧ replay e = m ∧ inspect h c m = some t ∧ e ≠ t

theorem loss (dom : Domain h c) :
    ¬ Includes h old c ↔ ∃ m ∈ modes, Lost h old c m := by
  constructor
  · intro fail
    obtain ⟨ev,hit⟩ := Classical.not_forall.mp fail
    haveI : Decidable (May h old ev) := decidable_of_iff _ may_iff.symm
    obtain ⟨before,after⟩ := Decidable.not_imp_iff_and_not.mp hit
    obtain ⟨v,seen⟩ := total dom (replay ev)
    exact ⟨_,member ev,ev,v,may_iff.mp before,rfl,seen,
      fun eq => after ⟨_,seen.trans (congrArg some eq.symm)⟩⟩
  · rintro ⟨_,_,ev,t,a,rfl,b,ne⟩ sub
    exact ne (Option.some.inj ((may_iff.mp (sub _ ⟨_,a⟩)).symm.trans b))

private theorem agree (ab : Includes h old c) (ba : Includes h c old)
    (a : inspect h old m = some e) (b : inspect h c m = some t) : e = t := by
  have matchA := may_iff.mp (ab e ⟨m,a⟩)
  have matchB := may_iff.mp (ba t ⟨m,b⟩)
  rcases canonical a with ⟨eq,_⟩ | eq
  · rw [eq] at matchA
    rcases canonical b with ⟨_,obs⟩ | eq'
    · exact Option.some.inj (matchA.symm.trans obs)
    · rw [eq',inspect_normalize] at matchB
      exact Option.some.inj (a.symm.trans matchB)
  · rw [eq,inspect_normalize] at matchA
    exact Option.some.inj (matchA.symm.trans b)

/-- The two installations may choose modes independently. Equality of
possible event sets forces equality under every shared policy, even
when both candidates are rejected structurally. -/
theorem same_iff :
    (Includes h old c ∧ Includes h c old) ↔ ∀ m, inspect h old m = inspect h c m := by
  constructor
  · rintro ⟨ab,ba⟩ m
    cases a : inspect h old m with
    | some e =>
      have dom := domain_of (may_iff.mp (ab e ⟨m,a⟩))
      obtain ⟨t,b⟩ := total dom m
      rw [b,agree ab ba a b]
    | none =>
      cases b : inspect h c m with
      | none => rfl
      | some t =>
        have dom := domain_of (may_iff.mp (ba t ⟨m,b⟩))
        obtain ⟨e,obs⟩ := total dom m
        rw [a] at obs
        cases obs
  · intro same
    exact ⟨fun _ ⟨m,obs⟩ => ⟨m,(same m).symm.trans obs⟩,
      fun _ ⟨m,obs⟩ => ⟨m,(same m).trans obs⟩⟩

theorem same_modes_iff :
    (Includes h old c ∧ Includes h c old) ↔
      ∀ m ∈ modes, inspect h old m = inspect h c m := by
  rw [same_iff]
  refine ⟨fun all m _ => all m,?_⟩
  intro five m
  have eq := five (normalize m) (PageModes.member m)
  rwa [inspect_normalize,inspect_normalize] at eq

end AbiLean.AliasModes
