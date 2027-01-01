/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.ExportLoss
import AbiLean.ExportAgreement

/-!
# Exactly what a partial observer can determine

An observation may be coarser than a Lean input. On each fiber the
maximal sound answer is the common verdict, if one exists. This is a
semantic upper bound, with no effectiveness assumption. The replay
provides collisions from independently linked, complete ELF files.
-/
namespace AbiLean.ExportBoundary
open CoverageContract CoverageTransfer ExportBuild ExportPolicy ExportAgreement
open ExportLoss (diagnose)

def Preserves (a : Axis) (x : Input) :=
  Includes (semantics x a .old) (semantics x a .replacement)

variable {a : Axis} {x y : Input} {r : Report}

theorem verdict (ok : Checks x r) :
    Preserves a x ↔ diagnose r a = none :=
  (inclusion ok .preserve).trans (ExportLoss.none_iff ok).symm

theorem certified (p : Policy Input) :
    CoverageMaximum.Certified Scope semantics graph model p := by
  rw [show Scope = Domain from funext fun _ => propext domain]
  exact ExportPolicy.certified p

theorem complete (ok : Scope x) (p : Policy Input) :
    ¬ Compatible semantics p x ↔
      ∃ a d, p x a d ∧ ∃ c ∈ ExportLoss.catalog, ExportLoss.Witness x a c :=
  ExportLoss.complete (domain.mp ok) p

variable {Y : Type} {view : Input → Y}

def Sound (view : Input → Y) (a : Axis) (f : Y → Option Bool) :=
  ∀ x, Scope x → ∀ b, f (view x) = some b → (Preserves a x ↔ b = true)

def Uniform (view : Input → Y) (a : Axis) (x : Input) :=
  ∀ y, Scope y → view x = view y → (Preserves a x ↔ Preserves a y)

/-- Even an oracle may report only "unknown" on an ambiguous fiber. -/
theorem collision (sx : Scope x) (sy : Scope y) (same : view x = view y)
    (pass : Preserves a x) (fail : ¬ Preserves a y)
    {f : Y → Option Bool} (sound : Sound view a f) : f (view x) = none := by
  cases hit : f (view x) with
  | none => rfl
  | some b =>
    have yes := (sound x sx b hit).mp pass
    rw [same] at hit
    exact (fail ((sound y sy b hit).mpr yes)).elim

theorem maximum (sx : Scope x) :
    (∃ f, Sound view a f ∧ f (view x) ≠ none) ↔ Uniform view a x := by
  constructor
  · rintro ⟨f,sound,answers⟩ y sy same
    obtain ⟨b,hit⟩ := Option.ne_none_iff_exists'.mp answers
    exact (sound x sx b hit).trans (sound y sy b (same ▸ hit)).symm
  · intro uniform
    classical
    refine ⟨fun z => if view x = z then some (decide (Preserves a x)) else none,?_,by simp⟩
    intro y sy b hit
    dsimp only at hit
    split at hit
    · rename_i same
      cases Option.some.inj hit
      rw [← uniform y sy same,decide_eq_true_eq]
    · contradiction

/-- Include the name requested by the client but no replacement
executable, header, compiler output description or receipts. -/
def frozen (x : Input) := (x.file,x.old.app,x.old.lib,x.replacement.lib)
def libraries (x : Input) := (x.file,x.old.lib,x.replacement.lib)

theorem sufficient (axis : a = .binary ∨ a = .frozenBehavior) :
    Uniform frozen a x := by
  intro y _ same
  simp only [frozen,Prod.mk.injEq] at same
  obtain ⟨file,app,lib,new⟩ := same
  rcases axis with rfl | rfl <;> unfold Preserves semantics raw <;>
    simp only [release,file,app,lib,new]

/-- These are the statuses for three successful runs only. The
independent replay also records the complete exit arguments. -/
def statuses (x : Input) (s : Nat × Nat × Nat) :=
  ∃ i j k, ExportLink.Returns x.old.app x.file x.old.lib i ∧
    ExportLink.Returns x.old.app x.file x.replacement.lib j ∧
    ExportLink.Returns x.replacement.app x.file x.replacement.lib k ∧
    s = (i % 256,j % 256,k % 256)

theorem status_collision {s : Nat × Nat × Nat} (sx : Scope x) (sy : Scope y)
    (hx : statuses x s) (hy : statuses y s)
    (pass : Preserves a x) (fail : ¬ Preserves a y) :
    ¬ ∃ f : (Nat × Nat × Nat) → Prop,
      ∀ z, Scope z → ∀ t, statuses z t → (Preserves a z ↔ f t) := by
  rintro ⟨f,equiv⟩
  exact fail ((equiv y sy s hy).mpr ((equiv x sx s hx).mp pass))

end AbiLean.ExportBoundary
