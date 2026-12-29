import AbiLean.SysvCxxVttDispatch

namespace AbiLean.SysvCxxVttLifetime

open AbiLean.HiddenContracts
open AbiLean.SysvCxxVttDispatch (Kind)

abbrev Profile := Bool × Bool
abbrev Edit := Profile × Profile

def profiles : List Profile := [(false, false), (false, true), (true, false), (true, true)]
def edits : List Edit := profiles.flatMap fun old => profiles.map fun new => (old, new)

theorem enumeration (e : Edit) : e ∈ edits := by
  rcases e with ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem count : edits.length = 16 := by decide
theorem unique : edits.Nodup := by decide

def label (p : Profile) : String :=
  (if p.1 then "1" else "0") ++ (if p.2 then "1" else "0")

def direction : Bool → Bool → Kind
  | false, true => .forward
  | true, false => .reverse
  | _, _ => .unchanged

def named (e : Edit) : Kind × Kind :=
  (direction e.1.1 e.2.1, direction e.1.2 e.2.2)

def broken (e : Edit) : Bool := e.1 != e.2

theorem named_sufficient : Exact named broken := by
  refine ⟨fun (a, b) => a != .unchanged || b != .unchanged, ?_⟩
  rintro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

def stripped (_ : Edit) : Unit := ()

theorem stripped_target_comparison_insufficient : ¬ Exact stripped broken := by
  intro h
  cases h.same_label ((false, false), (false, false)) ((false, false), (false, true)) rfl

inductive Probe
  | construction | completeObject | destruction
  deriving DecidableEq

def phase (p : Profile) : Probe → Nat
  | .construction => if p.1 then 10 else 20
  | .completeObject => 30
  | .destruction => if p.2 then 10 else 40

def observe (qs : List Probe) (e : Edit) :=
  qs.map fun q => (phase e.1 q, phase e.2 q)

def schedule : List Probe := [.construction, .destruction]

theorem native_sufficient : Exact (observe schedule) broken := by
  refine ⟨fun xs => xs.any fun (a, b) => a != b, ?_⟩
  rintro ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> rfl

private def only (q : Probe) : Profile := (q == .construction, q == .destruction)

theorem probe_required (qs : List Probe) (q : Probe) (active : q ∈ schedule)
    (exactness : Exact (observe qs) broken) : q ∈ qs := by
  apply Classical.byContradiction
  intro missing
  have damage : broken ((false, false), only q) = true := by
    cases q <;> simp_all [schedule, broken, only]
  have equal : observe qs ((false, false), (false, false)) =
      observe qs ((false, false), only q) := by
    apply List.map_congr_left
    intro r member
    have distinct : q ≠ r := fun eq => missing (eq ▸ member)
    cases q <;> cases r <;> simp_all [phase, only]
  have same := exactness.same_label _ _ equal
  rw [damage] at same
  contradiction

theorem minimum_probes (qs : List Probe) (exactness : Exact (observe qs) broken) :
    schedule.length ≤ qs.length := by
  have distinct : schedule.Nodup := by decide
  exact PackIndexing.required_length _ _ distinct fun q h => probe_required qs q h exactness

def scalarBasis : List (Bool × Bool) := [(false, false), (false, true), (true, false)]

def basis : List Edit := scalarBasis.flatMap fun (a, c) =>
  scalarBasis.map fun (b, d) => ((a, b), (c, d))

theorem basis_count : basis.length = 9 := by decide

theorem basis_covers (e : Edit) : named e ∈ basis.map named := by
  rcases e with ⟨⟨a, b⟩, ⟨c, d⟩⟩
  cases a <;> cases b <;> cases c <;> cases d <;> decide

theorem basis_distinct : (basis.map named).Nodup := by decide

theorem minimum_comparisons (selected : List Edit)
    (covers : ∀ e ∈ edits, named e ∈ selected.map named) : 9 ≤ selected.length := by
  have subset : basis.map named ⊆ selected.map named := by
    intro k member
    obtain ⟨e, _, rfl⟩ := List.mem_map.mp member
    exact covers e (enumeration e)
  simpa [basis, scalarBasis] using PackIndexing.required_length _ _ basis_distinct subset

end AbiLean.SysvCxxVttLifetime
