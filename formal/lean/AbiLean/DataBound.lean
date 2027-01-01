/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DataAgreement

/-!
# Two finite observations for a fixed host

The first return word can vary. The second word and the full payloads of
all three failure events are determined by the host. The exit observation
retains those failures separately and sees only four bits of the first word.
These are upper bounds. A given host need not realize every possible event.
-/
namespace AbiLean.DataBound
open DataFiles DataAgreement
open NeededMachine (result shifted)
open RelayFiles (File)

def Attained (h : Host) (e : Event) := ∃ c, Seen h c e

def code : Event → Nat
  | .dependency _ => 0
  | .version .. => 1
  | .symbol .. => 2
  | .returned x _ => x + 3

variable {h : Host} {c c' : Option File} {e e' : Event} {es : List Event}
  {x y x' y' : Nat}

theorem word_lt {mem : ElfCall.Memory} {p : Nat} (ok : ElfCall.word mem p = some x) :
    x < 2^32 := by
  obtain ⟨bs,_,load⟩ := Option.bind_eq_some.mp ok
  unfold SysvAccessProjection.load32 at load
  split at load
  · rename_i a b c d _ _
    cases load
    have ha : a.toNat < 256 := a.toNat_lt_size
    have hb : b.toNat < 256 := b.toNat_lt_size
    have hc : c.toNat < 256 := c.toNat_lt_size
    have hd : d.toNat < 256 := d.toNat_lt_size
    omega
  · contradiction

theorem code_lt (a : Attained h e) : code e < 2^32 + 3 := by
  obtain ⟨_,obs⟩ := a
  cases obs with
  | returned _ _ _ first _ => exact Nat.add_lt_add_right (word_lt first) 3
  | _ => simp [code,Base.missingVersion,Base.missingSymbol]

theorem code_injective (a : Attained h e) (b : Attained h e') (eq : code e = code e') :
    e = e' := by
  obtain ⟨_,s⟩ := a
  obtain ⟨_,t⟩ := b
  cases e <;> cases e' <;> simp [code] at eq
  case returned.returned => rw [eq,fixed_second s t]
  all_goals cases s <;> cases t
  all_goals
    first
    | apply congrArg (fun u : Base => Event.dependency u.need)
    | apply congrArg Base.missingVersion
    | apply congrArg Base.missingSymbol
    exact Primary.unique (h := h) (by assumption) (by assumption)

private theorem count {n : Nat} {encode : Event → Nat}
    (below : ∀ e ∈ es, encode e < n) (distinct : (es.map encode).Nodup) :
    es.length ≤ n := by
  have size : (es.map encode).length ≤ (List.range n).length := by
    apply FiniteViews.cardinality distinct
    intro x mem
    obtain ⟨e,h,rfl⟩ := List.mem_map.mp mem
    exact List.mem_range.mpr (below e h)
  simpa using size

theorem event_bound (seen : ∀ e ∈ es, Attained h e) (distinct : es.Nodup) :
    es.length ≤ 2^32 + 3 := by
  apply count (encode := code) (fun e mem => code_lt (seen e mem))
  exact List.pairwise_map.mpr (List.Pairwise.imp_of_mem
    (fun ma mb ne eq => ne (code_injective (seen _ ma) (seen _ mb) eq)) distinct)

def status : Event → Event ⊕ Nat
  | .returned x y => .inr (result x y % 256)
  | failure => .inl failure

theorem exit_iff (x z y : Nat) :
    result x y % 256 = result z y % 256 ↔ x % 16 = z % 16 := by
  unfold result shifted
  omega

theorem status_iff (a : Seen h c (.returned x y)) (b : Seen h c' (.returned x' y')) :
    status (.returned x y) = status (.returned x' y') ↔ x % 16 = x' % 16 := by
  rw [fixed_second a b]
  simp [status,exit_iff]

def statusCode : Event → Nat
  | .returned x _ => x % 16 + 3
  | e => code e

theorem statusCode_lt (e : Event) : statusCode e < 19 := by
  cases e <;> simp [statusCode,code] <;> omega

theorem statusCode_iff (a : Attained h e) (b : Attained h e') :
    statusCode e = statusCode e' ↔ status e = status e' := by
  cases e <;> cases e' <;> simp [statusCode,status,code]
  case returned.returned =>
    obtain ⟨_,sa⟩ := a
    obtain ⟨_,sb⟩ := b
    rw [fixed_second sa sb,exit_iff]
  all_goals simpa using code_injective a b rfl

theorem status_bound (seen : ∀ e ∈ es, Attained h e) (distinct : (es.map status).Nodup) :
    es.length ≤ 19 := by
  apply count (encode := statusCode) (fun e _ => statusCode_lt e)
  exact List.pairwise_map.mpr (List.Pairwise.imp_of_mem
    (fun ma mb ne eq => ne ((statusCode_iff (seen _ ma) (seen _ mb)).mp eq))
    (List.pairwise_map.mp distinct))

end AbiLean.DataBound
