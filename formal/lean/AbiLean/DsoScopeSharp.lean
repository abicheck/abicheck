/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DsoScopeCover
import AbiLean.DsoScopeSingleton
import AbiLean.DsoWitness

/-!
# The eight-view bound is attained

The same record has five distinct four-byte reads. The three overlapping
interior reads have identical process exit statuses. They must remain
distinct for a contract that observes EAX following RET.
-/
namespace AbiLean.DsoScopeSharp
open DsoLoad DsoCall DsoScope DsoImages DsoWitness

def shifted (d : UInt8) := changed.set 234 d

def readAt (d : UInt8) (v : Nat) : Observation :=
  { after with leaf := { after.leaf with off := d.toNat, code := [0x8b,0x47,d,0xc3], value := v } }

def one (lib : Bytes) : Scope := ⟨[(soname,lib)],[]⟩

set_option maxRecDepth 8192
set_option maxHeartbeats 3000000

theorem interior :
    inspect client (one (shifted 1)) = some (.returned (shifted 1) slot (readAt 1 184549376)) ∧
    inspect client (one (shifted 2)) = some (.returned (shifted 2) slot (readAt 2 720896)) ∧
    inspect client (one (shifted 3)) = some (.returned (shifted 3) slot (readAt 3 2816)) := by
  decide +kernel

/-- Comparing exit status alone loses a real behavioral difference. -/
theorem exit_collision :
    Keeps client (one (shifted 1)) 184549376 ∧
    ¬ Keeps client (one (shifted 2)) 184549376 ∧
    (readAt 1 184549376).leaf.value % 256 = (readAt 2 720896).leaf.value % 256 := by
  have fail : Witness client (one (shifted 2)) 184549376 .result :=
    (witness_iff interior.2.1).mpr (by decide)
  exact ⟨(keeps_iff interior.1).mpr ⟨_,rfl⟩,witness_excludes fail,rfl⟩

def eight : List View :=
  [.dependency,.version,.name,.value 7,.value 184549376,.value 720896,.value 2816,.value 11]

private theorem realized {s : Scope} {q : Reply} {v : View}
    (ok : inspect client s = some q) (eq : view (event q) = v) :
    Views client (Supported client) v :=
  ⟨s,all_inputs.2.mpr ⟨_,ok⟩,(seen_iff ok).mpr eq⟩

private theorem single {lib : Bytes} {q : DsoProjection.Outcome} {v : View}
    (ok : DsoProjection.inspect client soname lib = some q)
    (eq : view (event (annotate lib q)) = v) : Views client (Supported client) v := by
  apply realized (s := one lib) (q := annotate lib q) _ eq
  rw [one,inspect_singleton,ok]
  rfl

theorem attained : ∀ v ∈ eight, Views client (Supported client) v := by
  intro v mem
  simp only [eight,List.mem_cons,List.not_mem_nil,or_false] at mem
  rcases mem with rfl | rfl | rfl | rfl | rfl | rfl | rfl | rfl
  · exact realized (s := ⟨[([],old)],[]⟩) (q := .absent)
      (by rw [inspect_singleton,no_library]; rfl) rfl
  · exact single no_version rfl
  · exact single no_symbol rfl
  · exact single original rfl
  · exact realized interior.1 rfl
  · exact realized interior.2.1 rfl
  · exact realized interior.2.2 rfl
  · exact single replacement rfl

private theorem cardinality {vs ws : List View} (distinct : vs.Nodup)
    (included : ∀ x ∈ vs, x ∈ ws) : vs.length ≤ ws.length := by
  induction vs generalizing ws with
  | nil => simp
  | cons x xs ih =>
    obtain ⟨fresh,rest⟩ := List.nodup_cons.mp distinct
    have inside := included x (by simp)
    have tail : xs.length ≤ (ws.erase x).length := by
      apply ih rest
      intro y mem
      have ne : y ≠ x := fun e => fresh (e ▸ mem)
      exact (List.mem_erase_of_ne ne).mpr (included y (List.mem_cons_of_mem _ mem))
    rw [List.length_erase_of_mem inside] at tail
    have pos : 0 < ws.length := List.length_pos_of_mem inside
    rw [List.length_cons]
    omega

/-- Even allowing repeated representatives, a full cover of the views
of this fixed executable cannot use fewer than eight supported scopes. -/
theorem minimal {ss : List Scope} (valid : covers client ss)
    (cover : ∀ v, Views client (Supported client) v → Views client (· ∈ ss) v) :
    8 ≤ ss.length := by
  obtain ⟨es,ok⟩ := evaluate_iff.mpr valid
  have length : es.length = ss.length := by
    clear valid cover
    induction ss generalizing es with
    | nil => cases ok; rfl
    | cons s ss ih =>
      simp [evaluate,bind,Option.bind_eq_some,pure] at ok
      obtain ⟨q,_,tail,ht,rfl⟩ := ok
      exact congrArg Nat.succ (ih tail ht)
  have enough : eight.length ≤ (es.map view).length := by
    apply cardinality (by decide)
    intro v mem
    obtain ⟨s,hit,e,seen,rfl⟩ := cover v (attained v mem)
    exact List.mem_map.mpr ⟨e,(evaluate_mem ok _).mpr ⟨s,hit,seen⟩,rfl⟩
  rw [List.length_map,length] at enough
  exact enough

end AbiLean.DsoScopeSharp
