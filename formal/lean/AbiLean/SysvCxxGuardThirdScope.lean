import AbiLean.HiddenContracts
import AbiLean.PackIndexing

namespace AbiLean.SysvCxxGuardThirdScope

open AbiLean.HiddenContracts

/-- Third guard export, third storage export, global third load, and right called first. -/
abbrev Profile := Bool × Bool × Bool × Bool

def profiles : List Profile :=
  [false, true].flatMap fun g => [false, true].flatMap fun s =>
    [false, true].flatMap fun v => [false, true].map fun r => (g, s, v, r)

theorem profiles_complete (p : Profile) : p ∈ profiles := by
  rcases p with ⟨g, s, v, r⟩
  cases g <;> cases s <;> cases v <;> cases r <;> decide

theorem profiles_unique : profiles.Nodup := by decide

def caseName (p : Profile) : String :=
  (if p.1 then "guard" else "no-guard") ++ (if p.2.1 then "-storage" else "-no-storage") ++
    (if p.2.2.1 then "-global" else "-local") ++ (if p.2.2.2 then "-right-first" else "-left-first")

def sharedGuard (p : Profile) : Bool := p.1 && p.2.2.1

def sharedStorage (p : Profile) : Bool := p.2.1 && p.2.2.1

def first (p : Profile) : Nat := if p.2.2.2 then 29 else 17

def next (p : Profile) : Nat := if p.2.2.2 then 17 else 29

def firstAfter (p : Profile) : Nat :=
  if sharedStorage p && !sharedGuard p then next p else first p

def second (p : Profile) : Nat :=
  if sharedGuard p then (if sharedStorage p then first p else 0) else next p

def asNat (b : Bool) : Nat := if b then 1 else 0

def runtime (p : Profile) : List Nat :=
  let firstOwner := asNat p.2.2.2
  let secondOwner := asNat (!p.2.2.2)
  [asNat p.2.2.1, 0, asNat (sharedStorage p), first p, firstAfter p, second p,
    1, asNat (!sharedGuard p),
    if sharedStorage p then 2 else firstOwner, if sharedStorage p then 2 else secondOwner,
    asNat (sharedGuard p),
    if sharedGuard p then 2 else firstOwner, if sharedGuard p then 2 else secondOwner]

def released (p : Profile) : Profile := (false, false, p.2.2)

def broken (p : Profile) : Bool := runtime p != runtime (released p)

def addedExports (p : Profile) : Bool × Bool := (p.1, p.2.1)

theorem additions_alone_insufficient : ¬ Exact addedExports broken := by
  intro h
  cases h.same_label (true, false, false, false) (true, false, true, false) rfl

theorem scope_alone_insufficient : ¬ Exact (fun p : Profile => p.2.2.1) broken := by
  intro h
  cases h.same_label (false, false, true, false) (true, false, true, false) rfl

theorem additions_and_visibility_suffice :
    Exact (fun p => (addedExports p, p.2.2.1)) broken := by
  refine ⟨fun ((guard, storage), visible) => visible && (guard || storage), ?_⟩
  intro ⟨g, s, v, r⟩
  cases g <;> cases s <;> cases v <;> cases r <;> rfl

theorem first_after_alone_insufficient :
    ¬ Exact (fun p => (firstAfter (released p), firstAfter p)) broken := by
  intro h
  cases h.same_label (false, false, true, false) (true, false, true, false) rfl

theorem second_alone_insufficient :
    ¬ Exact (fun p => (second (released p), second p)) broken := by
  intro h
  cases h.same_label (false, false, true, false) (false, true, true, false) rfl

inductive Probe
  | firstAfterSecond | secondResult
  deriving DecidableEq

def observe (p : Profile) : Probe → Bool
  | .firstAfterSecond => firstAfter p != firstAfter (released p)
  | .secondResult => second p != second (released p)

def trace (qs : List Probe) (p : Profile) := qs.map (observe p)

def schedule : List Probe := [.firstAfterSecond, .secondResult]

theorem schedule_exact : Exact (trace schedule) broken := by
  refine ⟨fun results => results.contains true, ?_⟩
  intro ⟨g, s, v, r⟩
  cases g <;> cases s <;> cases v <;> cases r <;> rfl

theorem schedule_minimum (qs : List Probe) (h : Exact (trace qs) broken) :
    schedule.length ≤ qs.length := by
  cases qs with
  | nil => cases h.same_label (false, false, true, false) (true, false, true, false) rfl
  | cons q qs =>
    cases qs with
    | nil =>
      cases q with
      | firstAfterSecond =>
        cases h.same_label (false, false, true, false) (true, false, true, false) rfl
      | secondResult =>
        cases h.same_label (false, false, true, false) (false, true, true, false) rfl
    | cons _ _ => simp [schedule]

def joint (p : Profile) : (Bool × Bool) × List Nat := (addedExports p, runtime p)

theorem joint_distinguishes (p q : Profile) : joint p = joint q → p = q := by
  rcases p with ⟨g, s, v, r⟩
  rcases q with ⟨a, b, c, d⟩
  cases g <;> cases s <;> cases v <;> cases r <;>
    cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem minimum_joint (qs : List Profile)
    (covers : ∀ p, ∃ q ∈ qs, joint p = joint q) :
    profiles.length ≤ qs.length := by
  apply PackIndexing.required_length profiles qs profiles_unique
  intro p _
  obtain ⟨q, member, same⟩ := covers p
  exact (joint_distinguishes p q same).symm ▸ member

end AbiLean.SysvCxxGuardThirdScope
