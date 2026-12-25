import AbiLean.ApiVariants.Types

/-!
# An edit in another scope

A scope is a prefix of every C++ name. Renaming symbols one to one changes
neither which import finds its definition nor the contract behind it, so what
holds for an edit at global scope holds in every namespace, for every library
and every client. `extern "C"` is not such a renaming: it drops the parameter
types, and `Callable.lean` computes what follows.
-/
namespace AbiLean.ApiVariants
open AbiLean.ApiBasis (OldClient Rebuilt Library serves oldClient rebuilt)

variable {σ τ κ : Type} [DecidableEq σ] [DecidableEq τ] [DecidableEq κ]

def renamed (f : σ → τ) (l : Library σ κ) : Library τ κ := l.map fun e => (f e.1, e.2)

omit [DecidableEq κ] in
theorem bind_renamed (f : σ → τ) (inj : ∀ a b, f a = f b → a = b) (l : Library σ κ) (s : σ) :
    AbiLean.ApiBasis.bind (renamed f l) (f s) = AbiLean.ApiBasis.bind l s := by
  unfold AbiLean.ApiBasis.bind renamed
  induction l with
  | nil => rfl
  | cons e l ih =>
    by_cases h : e.1 = s
    · simp [h]
    · have : f e.1 ≠ f s := fun e' => h (inj _ _ e')
      simpa [List.find?_cons, h, this] using ih

/-- **Every edit keeps its outcome in every scope.** -/
theorem scope_keeps_outcome (f : σ → τ) (inj : ∀ a b, f a = f b → a = b)
    (needs : List (σ × κ)) (new : Library σ κ) :
    oldClient (needs.map fun n => (f n.1, n.2)) (renamed f new) = oldClient needs new := by
  unfold oldClient
  congr 1
  simp only [List.all_map, eq_iff_iff]
  constructor <;> intro h <;> rw [List.all_eq_true] at h ⊢ <;> intro n hn <;>
    have := h n hn <;>
    simpa [Function.comp, serves, bind_renamed f inj] using this

/-- A path in front of a name is such a renaming. -/
theorem prefix_injective (scope : List String) (a b : List String)
    (h : scope ++ a = scope ++ b) : a = b := List.append_cancel_left h

end AbiLean.ApiVariants
