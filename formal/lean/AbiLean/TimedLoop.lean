/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.SealLoop

/-!
# Binding when the next table read need not agree with the last one

An oracle decodes a fresh tape from the committed prefix. A stale short
plan, or a failed decode, is outside support. This differs from a version
or lookup refusal, which is a supported terminating outcome. No initial
plan or fuel appears in the execution relation.
-/
namespace AbiLean.TimedLoop
open DataPlan (Patch)
open LivePlan (Status)
open LiveLoop (Tape)

abbrev Plan := List Patch → Option (Tape Status)

inductive Move where
  | store (p : Patch)
  | stop (status : Option Status)
  deriving DecidableEq, Repr

def choose (n : Nat) : Option (Tape Status) → Move
  | none => .stop none
  | some t =>
    match t.writes[n]? with
    | some p => .store p
    | none => .stop (if n = t.writes.length then some t.stop else none)

def next (plan : Plan) (front : List Patch) := choose front.length (plan front)

inductive Run (plan : Plan) : List Patch → List Patch → Option Status → Prop
  | stop {front s} (endAt : next plan front = .stop s) : Run plan front [] s
  | step {front p more s} (now : next plan front = .store p)
      (tail : Run plan (front ++ [p]) more s) : Run plan front (p :: more) s

def Infinite (plan : Plan) :=
  ∃ path : Nat → List Patch, path 0 = [] ∧
    ∀ n, ∃ p, next plan (path n) = .store p ∧ path (n+1) = path n ++ [p]

def Bounded (plan : Plan) (bound : Nat) :=
  ∀ front t, plan front = some t → t.writes.length ≤ bound

def drive (plan : Plan) (front : List Patch) : Nat → Option (Tape (Option Status))
  | 0 => none
  | k+1 =>
    match next plan front with
    | .stop s => some ⟨[],s⟩
    | .store p => (drive plan (front ++ [p]) k).map fun rest => ⟨p :: rest.writes,rest.stop⟩

variable {plan : Plan} {front ps qs : List Patch} {s z : Option Status}
  {b n : Nat} {p : Patch}

theorem Run.unique (r : Run plan front ps s) (other : Run plan front qs z) :
    ps = qs ∧ s = z := by
  induction r generalizing qs with
  | stop ended =>
    cases other with
    | stop last => exact ⟨rfl,Move.stop.inj (ended.symm.trans last)⟩
    | step now => rw [ended] at now; contradiction
  | step h _ ih =>
    cases other with
    | stop last => rw [last] at h; contradiction
    | step now tail =>
      cases Move.store.inj (h.symm.trans now)
      obtain ⟨rfl,rfl⟩ := ih tail
      exact ⟨rfl,rfl⟩

theorem store_lt (bound : Bounded plan b) (h : next plan front = .store p) :
    front.length < b := by
  unfold next choose at h
  split at h
  · contradiction
  · rename_i t eq
    have fits := bound _ _ eq
    split at h
    · rename_i q hit
      have := (List.getElem?_eq_some_iff.mp hit).choose
      omega
    · contradiction

theorem terminates (bound : Bounded plan b) : ¬ Infinite plan := by
  rintro ⟨path,start,always⟩
  have count (n : Nat) : (path n).length = n := by
    induction n with
    | zero => rw [start]; rfl
    | succ n ih =>
      obtain ⟨_,_,eq⟩ := always n
      simp [eq,ih]
  obtain ⟨_,step,_⟩ := always b
  have lt := store_lt bound step
  rw [count] at lt
  exact (Nat.lt_irrefl b) lt

theorem total (bound : Bounded plan b) (fuel : b < front.length+n) (pos : 0 < n) :
    ∃ ps s, Run plan front ps s ∧ drive plan front n = some ⟨ps,s⟩ := by
  induction n generalizing front with
  | zero => contradiction
  | succ k ih =>
    rw [drive]
    cases h : next plan front with
    | stop v => exact ⟨_,_,.stop h,rfl⟩
    | store q =>
      have lt := store_lt bound h
      obtain ⟨xs,s,r,eq⟩ := ih (front := front ++ [q]) (by simp; omega) (by omega)
      exact ⟨_,_,.step h r,by simp [eq]⟩

theorem checked (bound : Bounded plan b) :
    drive plan [] (b+1) = some ⟨ps,s⟩ ↔ Run plan [] ps s := by
  obtain ⟨q,z,r,eq⟩ := total (front := []) (n := b+1) bound (by simp) (by omega)
  rw [eq]
  constructor
  · intro e
    cases Option.some.inj e
    exact r
  · intro other
    obtain ⟨rfl,rfl⟩ := r.unique other
    rfl

/-- Exact local observations. A changed full decode is harmless when
the committed slot and eventual stop still match. -/
def Aligned (plan : Plan) (front ps : List Patch) (s : Option Status) :=
  (∀ left p right, ps = left ++ p :: right → next plan (front ++ left) = .store p) ∧
    next plan (front ++ ps) = .stop s

theorem run_iff : Run plan front ps s ↔ Aligned plan front ps s := by
  induction ps generalizing front with
  | nil =>
    simp only [Aligned,List.append_nil]
    constructor
    · intro run
      cases run with
      | stop e => exact ⟨fun _ _ _ he => by simp at he,e⟩
    · exact fun ok => .stop ok.2
  | cons p ps ih =>
    constructor
    · intro run
      cases run with
      | step h tail =>
        obtain ⟨steps,last⟩ := ih.mp tail
        refine ⟨?_,by simpa using last⟩
        rintro (_|⟨q,l⟩) a r eq
        · cases eq; simpa using h
        · cases eq
          simpa using steps l a r rfl
    · rintro ⟨all,last⟩
      refine .step (by simpa using all [] p ps rfl) (ih.mpr ⟨?_,by simpa using last⟩)
      intro left a right split
      simpa using all (p :: left) a right (by simp [split])

theorem baseline {t : Tape Status}
    (fresh : ∀ left right, t.writes = left ++ right → plan left = some t) :
    Run plan [] t.writes (some t.stop) := by
  apply run_iff.mpr
  constructor
  · intro left p right split
    simp only [List.nil_append,next,fresh left _ split,choose,split]
    rw [List.getElem?_append_right (by omega),Nat.sub_self]
    simp

  · simp [next,fresh t.writes [] (by simp),choose,List.getElem?_eq_none (Nat.le_refl t.writes.length)]

theorem all_plans (o : LiveInstall.Order) (v : PhaseSchedule.Visit)
    (x : PhaseData.Inputs) (bases : OwnerPlacement.Bases)
    (memory : List Patch → DataMemory.Memory) :
    Bounded (fun front => SealLoop.read o v x bases front.length (memory front)) 8 := by
  intro front t read
  obtain ⟨y,_,rfl⟩ := Option.map_eq_some.mp read
  simp only [(o.perm _).length_eq]
  unfold SealLookup.writes SealLookup.earlier
  split <;> try split
  all_goals simp [SealLookup.relative]
  all_goals split <;> simp [SealLookup.relative]

end AbiLean.TimedLoop
