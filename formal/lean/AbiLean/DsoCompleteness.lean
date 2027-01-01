/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoWitness

/-!
# Relative completeness for one closed DSO search

The domain is given by supported table and instruction shapes. The
contract requires a binding and the promised EAX after RET for every
admissible bias and initial DI/AX. Neither definition uses inspect.
-/
namespace AbiLean.DsoCompleteness
open DsoProjection DsoLoad DsoTables DsoCall
open SysvBoundary (Slot)

variable {app file lib : Bytes} {expected : Nat}

/-- A mismatched filename needs no DSO parse. Only a matching version
and symbol need a supported call shape. Do not require a return value
equal to the contract or any particular verdict from the checker. -/
def Domain (app file lib : Bytes) : Prop :=
  ∃ c n, request app = some (c,n) ∧
    (n.library ≠ file ∨
      ∃ d e, offer lib = some (d,e) ∧ n.library = e.library ∧
        (n.version = e.version → n.name = e.name →
          ∃ o, Shape c.rx d.rx n.got e.value e.size o))

/-- This includes version admission and symbol binding. Equal process
status alone is insufficient for the full 32-bit contract. -/
def Holds (app file lib : Bytes) (expected : Nat) : Prop :=
  ∃ c d n e o, Bound app file lib n.got o c d n e ∧
    ∀ bias, Bias bias → ∀ di ax,
      run (ElfLoad.window c.rx) (ElfLoad.window d.rx)
        (relocate (words c) n.got bias e.value) bias 5
        (.live ⟨c.rx.entry,di,ax,none⟩) =
      some (.live ⟨c.rx.entry+12,o.leaf.ptr,expected,none⟩)

private theorem not_absent {c d : Image} {n : Need} {e : Export} :
    resolve c n d e ≠ some .absent := by
  intro res
  unfold resolve at res
  split at res
  · contradiction
  split at res
  · contradiction
  split at res <;> simp [Option.map_eq_some] at res

theorem domain_iff :
    Domain app file lib ↔ ∃ out, inspect app file lib = some out := by
  constructor
  · rintro ⟨c,n,req,ready⟩
    by_cases f : n.library = file
    · obtain ⟨d,e,offer',same,shape⟩ := ready.resolve_left (fun ne => ne f)
      have present : ∀ out, resolve c n d e = some out → inspect app file lib = some out :=
        fun _ h => (inspect_iff _ _ _ _).mpr ⟨c,n,req,.inr ⟨f,d,e,offer',h⟩⟩
      by_cases v : n.version = e.version
      · by_cases s : n.name = e.name
        · obtain ⟨o,checked⟩ := shape v s
          exact ⟨_,present (.returned n.got o)
            ((resolved_iff _ _ _ _ _ _).mpr ⟨same,v,s,rfl,checked⟩)⟩
        · exact ⟨_,present .symbol ((symbol_iff _ _ _ _).mpr ⟨same,v,s⟩)⟩
      · exact ⟨_,present .version ((version_iff _ _ _ _).mpr ⟨same,v⟩)⟩
    · exact ⟨.absent,(inspect_iff _ _ _ _).mpr ⟨c,n,req,.inl ⟨f,rfl⟩⟩⟩
  · rintro ⟨out,ok⟩
    obtain ⟨c,n,req,rest⟩ := (inspect_iff _ _ _ _).mp ok
    refine ⟨c,n,req,?_⟩
    rcases rest with ⟨miss,_⟩ | ⟨_,d,e,off,res⟩
    · exact .inl miss
    right
    refine ⟨d,e,off,?_⟩
    cases out with
    | absent =>
      exact (not_absent res).elim
    | version =>
      obtain ⟨same,ne⟩ := (version_iff _ _ _ _).mp res
      exact ⟨same,fun v _ => (ne v).elim⟩
    | symbol =>
      obtain ⟨same,_,ne⟩ := (symbol_iff _ _ _ _).mp res
      exact ⟨same,fun _ s => (ne s).elim⟩
    | returned slot o =>
      obtain ⟨same,_,_,rfl,h⟩ := (resolved_iff _ _ _ _ _ _).mp res
      exact ⟨same,fun _ _ => ⟨o,h⟩⟩

theorem holds_iff : Holds app file lib expected ↔
    ∃ slot o, inspect app file lib = some (.returned slot o) ∧ o.leaf.value = expected := by
  constructor
  · rintro ⟨c,d,n,e,o,bound,all⟩
    have bias : Bias 0x500000 := by unfold Bias; decide
    have one := (bound.dispatch _ bias).2.2.returned 0 0
    have eq := one.symm.trans (all _ bias 0 0)
    have val : o.leaf.value = expected := by simpa using eq
    exact ⟨n.got,o,(returned_iff _ _ _ _ _).mpr ⟨c,d,n,e,bound⟩,val⟩
  · rintro ⟨slot,o,ok,rfl⟩
    obtain ⟨c,d,n,e,h⟩ := (returned_iff _ _ _ _ _).mp ok
    have loc := h.location
    subst slot
    exact ⟨c,d,n,e,o,h,fun bias addr => (h.dispatch bias addr).2.2.returned⟩

def mechanisms : List Slot := [.dependency,.versionAdmission,.name,.result]

def cause (expected : Nat) : Outcome → Option Slot
  | .absent => some .dependency
  | .version => some .versionAdmission
  | .symbol => some .name
  | .returned _ o => if o.leaf.value = expected then none else some .result

theorem four : mechanisms.length = 4 ∧ mechanisms.Nodup := by decide

/-- No unsupported pair can witness a failure. In the domain we lose no
contract failures and introduce no false alarms. -/
theorem break_iff (supported : Domain app file lib) :
    ¬ Holds app file lib expected ↔
      ∃ out, inspect app file lib = some out ∧
        ∃ slot ∈ mechanisms, cause expected out = some slot := by
  obtain ⟨out,ok⟩ := domain_iff.mp supported
  rw [holds_iff,ok]
  cases out with
  | absent | version | symbol => simp [mechanisms,cause]
  | returned slot o =>
    by_cases same : o.leaf.value = expected <;> simp [mechanisms,cause,same]

/-- A concrete diagnosis implies both domain membership and violation.
In particular the unsupported outcome cannot be treated as a regression. -/
theorem sound {out : Outcome} {slot : Slot} (run : inspect app file lib = some out)
    (finding : cause expected out = some slot) :
    Domain app file lib ∧ slot ∈ mechanisms ∧ ¬ Holds app file lib expected := by
  have dom := domain_iff.mpr ⟨_,run⟩
  have inside : slot ∈ mechanisms := by
    cases out with
    | absent | version | symbol => simp [cause] at finding; subst slot; simp [mechanisms]
    | returned _ o =>
      by_cases eq : o.leaf.value = expected <;> simp [cause,eq] at finding
      subst slot
      simp [mechanisms]
  exact ⟨dom,inside,(break_iff dom).mpr ⟨_,run,slot,inside,finding⟩⟩

/-- A local witness, independent of inspect, cause and the list of slots.
If two checks would fail, only the first failed check has a witness.
A result witness compares the implementations on the old client's input. -/
inductive LocalFailure (app file lib : Bytes) (prior : Observation) : Slot → Prop
  | dependency {c n} (req : request app = some (c,n)) (miss : n.library ≠ file) :
      LocalFailure app file lib prior .dependency
  | version {c n d e} (req : request app = some (c,n)) (hit : n.library = file)
      (off : offer lib = some (d,e)) (same : n.library = e.library)
      (bad : n.version ≠ e.version) : LocalFailure app file lib prior .versionAdmission
  | name {c n d e} (req : request app = some (c,n)) (hit : n.library = file)
      (off : offer lib = some (d,e)) (same : n.library = e.library)
      (version : n.version = e.version) (bad : n.name ≠ e.name) :
      LocalFailure app file lib prior .name
  | result {slot o c d n e} (binding : Bound app file lib slot o c d n e)
      (diff : SysvBoundary.FirstMismatch (implementation prior.leaf.code)
        (implementation o.leaf.code) [] 1 (application prior.leaf.record) .result) :
      LocalFailure app file lib prior .result

variable {prevFile prevLib : Bytes} {prevSlot : Nat} {prior : Observation}

private theorem result_iff {slot : Nat} {o : Observation}
    (before : inspect app prevFile prevLib = some (.returned prevSlot prior))
    (after : inspect app file lib = some (.returned slot o)) :
    prior.leaf.value ≠ o.leaf.value ↔ SysvBoundary.FirstMismatch
      (implementation prior.leaf.code) (implementation o.leaf.code)
      [] 1 (application prior.leaf.record) .result := by
  obtain ⟨_,_,_,_,a⟩ := (returned_iff _ _ _ _ _).mp before
  obtain ⟨_,_,_,_,b⟩ := (returned_iff _ _ _ _ _).mp after
  cases Option.some.inj (a.executable.symm.trans b.executable)
  cases Option.some.inj (a.imported.symm.trans b.imported)
  have eq := a.selected.symm.trans b.selected
  subst file
  exact replacement_iff before after

theorem local_iff {k : Slot}
    (before : inspect app prevFile prevLib = some (.returned prevSlot prior)) :
    LocalFailure app file lib prior k ↔
    ∃ out, inspect app file lib = some out ∧ cause prior.leaf.value out = some k := by
  constructor
  · intro h
    cases h with
    | dependency req miss =>
      exact ⟨.absent,(inspect_iff _ _ _ _).mpr ⟨_,_,req,.inl ⟨miss,rfl⟩⟩,rfl⟩
    | version req hit off same bad =>
      exact ⟨.version,(inspect_iff _ _ _ _).mpr ⟨_,_,req,.inr ⟨hit,_,_,off,
        (version_iff _ _ _ _).mpr ⟨same,bad⟩⟩⟩,rfl⟩
    | name req hit off same ver bad =>
      exact ⟨.symbol,(inspect_iff _ _ _ _).mpr ⟨_,_,req,.inr ⟨hit,_,_,off,
        (symbol_iff _ _ _ _).mpr ⟨same,ver,bad⟩⟩⟩,rfl⟩
    | result binding diff =>
      have ok := (returned_iff _ _ _ _ _).mpr ⟨_,_,_,_,binding⟩
      exact ⟨_,ok,if_neg (Ne.symm ((result_iff before ok).mpr diff))⟩
  · rintro ⟨out,ok,found⟩
    obtain ⟨c,n,req,rest⟩ := (inspect_iff _ _ _ _).mp ok
    rcases rest with ⟨ne,rfl⟩ | ⟨hit,d,e,off,res⟩
    · cases found
      exact .dependency req ne
    cases out with
    | absent =>
      exact (not_absent res).elim
    | version =>
      cases found
      obtain ⟨same,bad⟩ := (version_iff _ _ _ _).mp res
      exact .version req hit off same bad
    | symbol =>
      cases found
      obtain ⟨same,ver,bad⟩ := (symbol_iff _ _ _ _).mp res
      exact .name req hit off same ver bad
    | returned slot o =>
      by_cases eq : o.leaf.value = prior.leaf.value
      · simp [cause,eq] at found
      simp [cause,eq] at found
      subst k
      obtain ⟨_,_,_,_,binding⟩ := (returned_iff _ _ _ _ _).mp ok
      exact .result binding ((result_iff before ok).mp (Ne.symm eq))

/-- The reference value comes from a successful old run. For the same
executable, every supported replacement that loses this contract has
exactly one first failing slot. Witnesses need not themselves be unique. -/
theorem replacement_complete
    (before : inspect app prevFile prevLib = some (.returned prevSlot prior))
    (domain : Domain app file lib) :
    Holds app prevFile prevLib prior.leaf.value ∧
    (¬ Holds app file lib prior.leaf.value ↔
      ∃ k ∈ mechanisms, LocalFailure app file lib prior k ∧
        ∀ j, LocalFailure app file lib prior j → j = k) := by
  refine ⟨holds_iff.mpr ⟨_,_,before,rfl⟩,?_⟩
  constructor
  · intro broken
    obtain ⟨out,ok,k,mem,finding⟩ := (break_iff domain).mp broken
    refine ⟨k,mem,(local_iff before).mpr ⟨out,ok,finding⟩,?_⟩
    intro j other
    obtain ⟨out',ok',finding'⟩ := (local_iff before).mp other
    cases Option.some.inj (ok.symm.trans ok')
    exact Option.some.inj (finding'.symm.trans finding)
  · rintro ⟨k,_,localFail,_⟩
    obtain ⟨_,ok,finding⟩ := (local_iff before).mp localFail
    exact (sound ok finding).2.2

open DsoImages DsoWitness

/-- The client and its requirement stay fixed. All four failure
mechanisms are reachable. Absence is a closed-search example only. -/
theorem fixtures :
    Holds client soname old 7 ∧ Holds client soname moved 7 ∧
    ¬ Holds client soname changed 7 ∧ ¬ Holds client soname wrongVersion 7 ∧
    ¬ Holds client soname missing 7 ∧ ¬ Holds client [] old 7 := by
  exact ⟨holds_iff.mpr ⟨_,_,original,rfl⟩,holds_iff.mpr ⟨_,_,moved_address,rfl⟩,
    (sound (expected := 7) (slot := .result) replacement (by decide)).2.2,
    (sound (expected := 7) (slot := .versionAdmission) no_version rfl).2.2,
    (sound (expected := 7) (slot := .name) no_symbol rfl).2.2,
    (sound (expected := 7) (slot := .dependency) no_library rfl).2.2⟩

/-- The "miss_tag" provider with both the version string and hash
changed to TAG_2.0. Version admission precedes name lookup. -/
def bothWrong := (missing.set 274 50).set 361 37

set_option maxRecDepth 8192 in
set_option maxHeartbeats 2000000 in
theorem version_first :
    LocalFailure client soname bothWrong before .versionAdmission ∧
    ¬ LocalFailure client soname bothWrong before .name := by
  have version : inspect client soname bothWrong = some .version := by decide +kernel
  refine ⟨(local_iff original).mpr ⟨_,version,rfl⟩,?_⟩
  intro h
  obtain ⟨out,ok,bad⟩ := (local_iff original).mp h
  cases Option.some.inj (ok.symm.trans version)
  cases bad

end AbiLean.DsoCompleteness
