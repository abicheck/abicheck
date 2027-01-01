/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.LifetimeVM

/-!
# Which byte will this mapping read?

These are local laws for a page, an arbitrary file alias and an
arbitrary replacement range. They do not depend on a selected sample
or on the observations being equal.
-/
namespace AbiLean.LifetimePage
open LifetimeVM
open LifetimeHandles (Ref put)

variable {α : Type} {s : State α} {a b i j n k start len off : Nat}
  {p : Page α} {x : α}

theorem bounds (a : Nat) : page a ≤ a ∧ a < page a + 4096 ∧ page a + a % 4096 = a := by
  unfold page
  omega

theorem window (ok : Window start len) (a : Nat) :
    (start ≤ page a ∧ page a < start + len) ↔ start ≤ a ∧ a < start + len := by
  obtain ⟨u,v,_⟩ := ok
  unfold page
  omega

theorem installed (ok : Window start len) (hit : start ≤ a ∧ a < start+len)
    (s : State α) (r : Ref) (off : Nat) :
    (install s r start len off).pages (page a) =
      some ⟨r,off+(page a-start),s.fresh,none⟩ ∧
    peek (install s r start len off) a = some (s.files r.key (off+(a-start))) := by
  have w := (window ok a).mpr hit
  have eq : off + (page a-start) + a%4096 = off + (a-start) := by
    have := bounds a
    omega
  simp [peek,install,w,Page.byte,eq]

theorem removed (ok : Window start len) (hit : start ≤ a ∧ a < start+len)
    (s : State α) :
    (remove s start len).pages (page a) = none ∧ peek (remove s start len) a = none := by
  have w := (window ok a).mpr hit
  simp [remove,w,peek]

theorem away (ok : Window start len) (miss : ¬(start ≤ a ∧ a < start+len))
    (s : State α) (r : Ref) (off : Nat) :
    (install s r start len off).pages (page a) = s.pages (page a) ∧
    peek (install s r start len off) a = peek s a ∧
    (remove s start len).pages (page a) = s.pages (page a) ∧
    peek (remove s start len) a = peek s a := by
  have w := mt (window ok a).mp miss
  simp [install,remove,peek,w]

/-- A store affects the value of one byte, but the source of future
reads on its entire page. -/
theorem private_byte (found : s.pages (page a) = some p) (b : Nat) (x : α) :
    peek (store s p a x) b = if b = a then some x else peek s b := by
  by_cases same : page b = page a
  · have eq : b%4096 = a%4096 ↔ b = a := by
      have := bounds a
      have := bounds b
      omega
    simp [peek,store,put,same,found,Page.byte,Page.freeze,eq,apply_ite]
    split <;> simp_all
  · have ne : b ≠ a := fun eq => same (congrArg page eq)
    simp [peek,store,put,same,ne]

theorem detached (same : page b = page a) (s : State α) (p : Page α) (x : α)
    (later : Files α) :
    peek {store s p a x with files := later} b = peek (store s p a x) b := by
  simp [peek,store,same,put,Page.freeze,Page.byte]

def Follows (s : State α) (a key i : Nat) :=
  ∃ p, s.pages (page a) = some p ∧ p.copy = none ∧ p.ref.key = key ∧ p.base+a%4096 = i

theorem follows (selected : Follows s a k i) : peek s a = some (s.files k i) := by
  obtain ⟨p,hit,clean,rfl,rfl⟩ := selected
  simp [peek,hit,Page.byte,clean]

/-- An in-place write is visible exactly on the still-shared aliases
of the byte. The test also checks whether the value actually changed. -/
theorem change_iff :
    peek (write s k i x) a ≠ peek s a ↔ Follows s a k i ∧ x ≠ s.files k i := by
  cases h : s.pages (page a) with
  | none => simp [Follows,peek,write,h]
  | some p =>
    cases z : p.copy with
    | some q => simp [Follows,peek,write,h,Page.byte,z]
    | none =>
      by_cases hit : p.ref.key = k
      · by_cases eq : p.base+a%4096 = i <;>
          simp [Follows,peek,write,h,Page.byte,z,put,hit,eq]
      · simp [Follows,peek,write,h,Page.byte,z,put,hit]

theorem private_write (same : page b = page a) (s : State α) (p : Page α) (x y : α)
    (k i : Nat) :
    peek (write (store s p a x) k i y) b = peek (store s p a x) b :=
  detached same s p x _

/-- Replacement does not resurrect the previously detached copy. -/
theorem reused (ok : Window start len) (hit : start ≤ a ∧ a < start+len)
    (s : State α) (r : Ref) (off : Nat) :
    peek (install (remove s start len) r start len off) a =
      some (s.files r.key (off+(a-start))) :=
  (installed ok hit _ r off).2

end AbiLean.LifetimePage
