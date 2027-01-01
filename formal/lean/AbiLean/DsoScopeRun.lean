/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeSpec

/-!
# What the caller observes

Binary binding, the defining object's bytes, the returned register and
process exit are distinct observables. Execution uses the selected
object's code window and bias. Other images contribute only to lookup.
-/
namespace AbiLean.DsoScope
open DsoLoad DsoTables DsoCall
open DsoProjection (words)
open SysvBoundary (Slot)

variable {app : Bytes} {s : Scope} {c : Image} {n : Need} {w : Object}
  {b di ax : Nat} {r : Link} {q : Reply}

/-- No instruction shape is needed to decide eager binding. -/
def Bindable (app : Bytes) (s : Scope) : Prop :=
  ∃ c n w, Resolution app s (.bound c n w)

theorem bindable_iff : Bindable app s ↔ ∃ c n w, link app s = some (.bound c n w) := by
  simp only [Bindable,link_iff]

def CanRun : Link → Prop
  | .bound c n w => ∃ o, Shape c.rx w.image.rx n.got w.sym.value w.sym.size o
  | _ => True

def Profile (app : Bytes) (s : Scope) : Prop :=
  ∃ r, Resolution app s r ∧ CanRun r

/-- The instruction restriction is imposed only at the selected target.
In particular the ignored suffix of the file search is unrestricted. -/
theorem profile_iff : Profile app s ↔ ∃ q, inspect app s = some q := by
  constructor
  · rintro ⟨r,res,able⟩
    rw [inspect,link_iff.mpr res,Option.some_bind]
    cases r with
    | absent | symbol | version => exact ⟨_,rfl⟩
    | bound c n w =>
      obtain ⟨o,shape⟩ := able
      exact ⟨.returned w.raw n.got o,by rw [finish,(check_iff _ _ _ _ _ _).mpr shape]; rfl⟩
  · rintro ⟨q,ok⟩
    obtain ⟨r,res,done⟩ := Option.bind_eq_some.mp ok
    refine ⟨r,link_iff.mp res,?_⟩
    cases r with
    | absent | symbol | version => trivial
    | bound c n w =>
      unfold finish at done
      cases eq : check c.rx w.image.rx n.got w.sym.value w.sym.size with
      | none => simp [eq] at done
      | some o => exact ⟨o,(check_iff _ _ _ _ _ _).mp eq⟩

theorem returned_iff {provider : Bytes} {got : Nat} {o : Observation} :
    inspect app s = some (.returned provider got o) ↔
    ∃ c n w, Resolution app s (.bound c n w) ∧ w.raw = provider ∧ n.got = got ∧
      Shape c.rx w.image.rx n.got w.sym.value w.sym.size o := by
  constructor
  · intro ok
    obtain ⟨r,res,done⟩ := Option.bind_eq_some.mp ok
    cases r with
    | absent | symbol | version => cases done
    | bound c n w =>
      cases eq : check c.rx w.image.rx n.got w.sym.value w.sym.size with
      | none => simp [finish,eq] at done
      | some obs =>
        simp [finish,eq] at done
        obtain ⟨rfl,rfl,rfl⟩ := done
        exact ⟨c,n,w,link_iff.mp res,rfl,rfl,(check_iff _ _ _ _ _ _).mp eq⟩
  · rintro ⟨c,n,w,res,rfl,rfl,shape⟩
    rw [inspect,link_iff.mpr res,Option.some_bind,finish,(check_iff _ _ _ _ _ _).mpr shape]
    rfl

/-- A raw accepted run identifies the supplying file, establishes the
relocation and executes through RET and exit for every allowed bias. -/
theorem files_to_execution {provider : Bytes} {got : Nat} {o : Observation}
    (ok : inspect app s = some (.returned provider got o)) :
    ∃ c n w, Resolution app s (.bound c n w) ∧ Client app c n ∧
      File provider w ∧ exports n w ∧ n.got = got ∧
      (provider ∈ s.earlier ∨ (n.library,provider) ∈ s.entries) ∧
      SysvAccessProjection.checkRead o.leaf.code o.leaf.record o.leaf.off o.leaf.value = true ∧
      ∀ b, Bias b →
        let patched := relocate (words c) got b w.sym.value
        patched got = some (b + o.leaf.target) ∧
        (∀ a, a ≠ got → patched a = words c a) ∧ Execution c.rx w.image.rx patched b o := by
  obtain ⟨c,n,w,res,rfl,rfl,shape⟩ := returned_iff.mp ok
  obtain ⟨cli,file,matchSym,origin⟩ := res.source
  refine ⟨c,n,w,res,cli,file,matchSym,rfl,origin,model shape,?_⟩
  intro b hb
  obtain ⟨target,rest⟩ := relocation (words c) n.got b w.sym.value
  have eq : o.leaf.target = w.sym.value := shape.2.2.2.1
  exact ⟨eq.symm ▸ target,rest,execute shape hb _⟩

inductive Event where
  | absent
  | version
  | symbol
  | returned (provider : Bytes) (eax : Nat)
  deriving DecidableEq, Repr

def event : Reply → Event
  | .absent => .absent
  | .version => .version
  | .symbol => .symbol
  | .returned provider _ o => .returned provider o.leaf.value

/-- This semantics observes a loader rejection or executes five machine
steps starting from the entry point. No certificate, code shape or
checker output occurs in its definition. -/
inductive Observes (app : Bytes) (s : Scope) (b di ax : Nat) : Event → Prop
  | absent (h : Resolution app s .absent) : Observes app s b di ax .absent
  | version (h : Resolution app s .version) : Observes app s b di ax .version
  | symbol (h : Resolution app s .symbol) : Observes app s b di ax .symbol
  | returned {c n w arg value} (h : Resolution app s (.bound c n w))
      (steps : run (ElfLoad.window c.rx) (ElfLoad.window w.image.rx)
        (relocate (words c) n.got b w.sym.value) b 5 (.live ⟨c.rx.entry,di,ax,none⟩) =
        some (.live ⟨c.rx.entry+12,arg,value,none⟩)) :
      Observes app s b di ax (.returned w.raw value)

theorem Observes.unique {u v : Event}
    (x : Observes app s b di ax u) (y : Observes app s b di ax v) : u = v := by
  cases x with
  | absent a | version a | symbol a =>
    cases y with
    | absent b | version b | symbol b | returned b _ => cases a.unique b <;> rfl
  | returned a step =>
    cases y with
    | absent b | version b | symbol b => cases a.unique b
    | returned b step' =>
      cases a.unique b
      cases Option.some.inj (step.symm.trans step')
      rfl

theorem realizes (ok : inspect app s = some q) (hb : Bias b) :
    Observes app s b di ax (event q) := by
  cases q with
  | returned provider got o =>
    obtain ⟨c,n,w,res,rfl,rfl,shape⟩ := returned_iff.mp ok
    exact .returned res ((execute shape hb (words c)).returned di ax)
  | _ =>
    obtain ⟨r,res,done⟩ := Option.bind_eq_some.mp ok
    cases r <;> simp [finish,Option.map_eq_some] at done
    first | exact .absent (link_iff.mp res) | exact .version (link_iff.mp res)
          | exact .symbol (link_iff.mp res)

/-- Both directions, including completeness from the operational
semantics. No correspondence result is assumed by Profile. -/
theorem observes_iff {e : Event} (profile : Profile app s) (hb : Bias b) :
    Observes app s b di ax e ↔ ∃ q, inspect app s = some q ∧ event q = e := by
  constructor
  · intro h
    obtain ⟨q,ok⟩ := profile_iff.mp profile
    exact ⟨q,ok,(realizes ok hb).unique h⟩
  · rintro ⟨q,ok,rfl⟩
    exact realizes ok hb

end AbiLean.DsoScope
