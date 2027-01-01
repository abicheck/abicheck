/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PackIndexing

/- C++17 [class.access] and [class.protected]. A non-static member of
   Ticket is used by an unrelated caller, a derived member via its own
   object, or a member of Ticket. All name the same member. -/
namespace AbiLean.ApiVariants.FieldAccess

inductive Access where
  | pub | prot | priv
  deriving DecidableEq, Repr

open Access

def word : Access → String
  | pub => "public"
  | prot => "protected"
  | priv => "private"

inductive Reader where
  | outside | derived | owner
  deriving DecidableEq

def allowed : Access → Reader → Bool
  | pub, _ | _, .owner | prot, .derived => true
  | _, _ => false

def lost (a b : Access) :=
  [Reader.outside, .derived, .owner].any fun r => allowed a r && !allowed b r

theorem loss (a b : Access) :
    lost a b = true ↔ ∃ r, allowed a r = true ∧ allowed b r = false := by
  simp only [lost, List.any_eq_true, Bool.and_eq_true, Bool.not_eq_true']
  constructor
  · rintro ⟨r,_,h⟩
    exact ⟨r,h⟩
  · rintro ⟨r,h⟩
    exact ⟨r, by cases r <;> simp, h⟩

def access (keyClass : Bool) : Option Access → Access
  | some a => a
  | none => if keyClass then priv else pub

def report (a b : Access) : List String :=
  if a = b then ["NO_CHANGE"] else
  let n := lost a b
  let verb := if n then "narrowed" else "widened"
  [if n then "API_BREAK" else "COMPATIBLE",
   if n then "field_access_changed" else "field_access_widened", "Ticket",
   s!"Field access level {verb}: Ticket::price ({word a} → {word b})", word a, word b]

theorem source_break (a b : Access) :
    (report a b).head? = some "API_BREAK" ↔ ∃ r, allowed a r = true ∧ allowed b r = false := by
  rw [← loss]
  cases a <;> cases b <;> decide

def basis := [(pub,pub),(pub,prot),(pub,priv),(prot,pub),(prot,priv),(priv,pub),(priv,prot)]
def reports := basis.map fun (a,b) => report a b

theorem covered (a b : Access) : report a b ∈ reports := by
  cases a <;> cases b <;> decide

/-- Same key on both sides. Each side may omit the label independently.
    Use the explicit struct spelling of each effective access in the basis. -/
def canonical (a b : Access) := if a = b then (pub,pub) else (a,b)

theorem preserves (key : Bool) (x y : Option Access) :
    let a := access key x
    let b := access key y
    let p := canonical a b
    p ∈ basis ∧ report p.1 p.2 = report a b := by
  suffices ∀ a b : Access, canonical a b ∈ basis ∧
      report (canonical a b).1 (canonical a b).2 = report a b from
    this (access key x) (access key y)
  intro a b
  cases a <;> cases b <;> decide

/-- Erasing either effective access cannot preserve the declaration report. -/
theorem need_each :
    (¬ ∃ f : Access → List String, ∀ a b, f a = report a b) ∧
    (¬ ∃ f : Access → List String, ∀ a b, f b = report a b) := by
  constructor
  · rintro ⟨_,h⟩
    exact (by decide : report pub pub ≠ report pub priv)
      ((h pub pub).symm.trans (h pub priv))
  · rintro ⟨_,h⟩
    exact (by decide : report priv priv ≠ report pub priv)
      ((h priv priv).symm.trans (h pub priv))

theorem minimum (s : List (Access × Access))
    (h : ∀ a b, report a b ∈ s.map (fun (x,y) => report x y)) : 7 ≤ s.length := by
  have sub : reports ⊆ s.map (fun (x,y) => report x y) := by
    intro r hr
    obtain ⟨⟨a,b⟩,_,rfl⟩ := List.mem_map.mp hr
    exact h a b
  have bound := PackIndexing.required_length _ _ (by decide : reports.Nodup) sub
  rw [List.length_map] at bound
  exact bound

def exportRows : IO Unit := do
  for (a,b) in basis do
    IO.println (String.intercalate "\t" ([word a, word b] ++ report a b))

end AbiLean.ApiVariants.FieldAccess
