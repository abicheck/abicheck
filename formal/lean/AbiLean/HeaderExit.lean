/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderRaw
import AbiLean.FiniteViews

/-!
# Information lost when observing only the exit byte

The result of a successful direct read is an ordinary nonnegative int.
We model a normal exit exposing only its low eight bits. This observation
omits compilation failures, signals, and other process state. The lower
bounds quantify over the entire admitted integer range, with no extra
access to program text. A fixed pair of concrete files can have a much
smaller set of possible values.
-/
namespace AbiLean.HeaderExit
open HeaderSyntax (Header Record Ty Field Init)
open HeaderElab (Elaborates Initializes Scope Members)
open HeaderRaw (File Ready Returns Select)
open SourceProjection (Use Value Env Binds)
open HeaderLex (Bytes)

variable {ds : List Record} {v : Value} {e a b : Env} {n : Int}
  {u : Use} {h : Header} {raw : Bytes} {x : HeaderRaw.Files}

private theorem bound_member {d : String × Value} {name : String} (hit : Binds e name d) :
    d ∈ e := by
  obtain ⟨_,pre,post,rfl,_⟩ := hit
  exact List.mem_append.mpr (.inr (List.mem_cons_self ..))

private theorem member_value {fs : List Field} {xs : List Init} {d : String × Value}
    (args : Members ds fs xs e) (hit : d ∈ e) :
    ∃ ty z, Initializes ds ty z d.2 := by
  induction fs generalizing xs e with
  | nil => cases args; contradiction
  | cons f fs ih =>
    cases args with
    | cons first more =>
      rcases List.mem_cons.mp hit with rfl | later
      · exact ⟨_,_,first⟩
      · exact ih more later

private theorem object_value {obj} {d : String × Value} (scope : Scope ds obj e)
    (hit : d ∈ e) : ∃ ty z, Initializes ds ty z d.2 := by
  cases scope with
  | empty => contradiction
  | object init =>
    cases List.mem_singleton.mp hit
    exact ⟨_,_,init⟩

theorem selected {ty z fields} (init : Initializes ds ty z v)
    (result : Select v fields n) : 0 ≤ n ∧ n < 2^31 := by
  induction result generalizing ty z with
  | integer => cases init with | scalar fit => rw [Int.ofNat_eq_coe]; omega
  | field hit _ ih =>
    cases init with
    | record _ members =>
      obtain ⟨_,_,value⟩ := member_value members (bound_member hit)
      exact ih value

theorem range (ok : Elaborates h e) (ret : Returns e u n) : 0 ≤ n ∧ n < 2^31 := by
  obtain ⟨_,outer,inner,global,localObj,rfl⟩ := ok
  obtain ⟨_,hit,result⟩ := ret
  rcases List.mem_append.mp (bound_member hit) with first | last
  · obtain ⟨_,_,init⟩ := object_value localObj first
    exact selected init result
  · obtain ⟨_,_,init⟩ := object_value global last
    exact selected init result

theorem bounds (file : File raw e) (ret : Returns e u n) : 0 ≤ n ∧ n < 2^31 := by
  obtain ⟨_,_,_,_,_,ok⟩ := file
  exact range ok ret

theorem old_bound (ok : Ready x u a b) (ret : Returns a u n) : 0 ≤ n ∧ n < 2^31 :=
  bounds ok.2.1 ret

theorem new_bound (ok : Ready x u a b) (ret : Returns b u n) : 0 ≤ n ∧ n < 2^31 :=
  bounds ok.2.2 ret

/-- Tight already for one scalar object at the AST level. -/
theorem realizable (x : Int) :
    (∃ h e u, Elaborates h e ∧ Returns e u x) ↔ 0 ≤ x ∧ x < 2^31 := by
  constructor
  · rintro ⟨_,_,_,typed,got⟩
    exact range typed got
  · intro fit
    let header : Header := ⟨[],some ⟨.scalar,"cfg",.num x.toNat⟩,none⟩
    let env : Env := [("cfg",.integer x)]
    refine ⟨header,env,⟨"cfg",[]⟩,?_,HeaderRaw.returns_iff.mpr rfl⟩
    have init : Initializes [] .scalar (.num x.toNat) (.integer x) := by
      have i := Initializes.scalar (ds := []) (n := x.toNat) (by omega)
      rwa [Int.ofNat_eq_coe,Int.toNat_of_nonneg fit.1] at i
    exact ⟨⟨by simp,by simp [HeaderElab.Ordered]⟩,env,[],.object init,.empty,rfl⟩

def status (x : Int) : Nat := x.toNat % 256

def Fiber (code : Nat) (x : Int) := 0 ≤ x ∧ x < 2^31 ∧ status x = code

def restore (code tag : Nat) : Int := ↑(code + 256 * tag)

theorem status_lt (x : Int) : status x < 256 := Nat.mod_lt _ (by decide)

theorem status_eq (h : 0 ≤ n) : (status n : Int) = n % 256 := by
  unfold status
  omega

theorem restore_iff {code tag : Nat} (ok : code < 256) :
    Fiber code (restore code tag) ↔ tag < 2^23 := by
  unfold Fiber status restore
  omega

theorem split {code : Nat} (ok : Fiber code n) :
    n.toNat / 256 < 2^23 ∧ restore code (n.toNat / 256) = n := by
  unfold Fiber status at ok
  unfold restore
  omega

/-- A one-to-one parametrization at each fixed status, including 0 and 255. -/
theorem ambiguity {code : Nat} (ok : code < 256) (x : Int) :
    Fiber code x ↔ ∃ k : Fin (2^23), restore code k.val = x ∧
      ∀ j : Fin (2^23), restore code j.val = x → j = k := by
  constructor
  · intro h
    obtain ⟨lt,eq⟩ := split h
    refine ⟨⟨_,lt⟩,eq,?_⟩
    intro j same
    apply Fin.ext
    unfold restore at eq same
    simp only
    omega
  · rintro ⟨k,rfl,_⟩
    exact (restore_iff ok).mpr k.isLt

/-- The meter may inspect the whole result, and the decoder receives
both the exit code and the chosen extra tag. -/
def Possible (code tags : Nat) : Prop :=
  ∃ (meter : Int → Fin tags) (decode : Nat → Fin tags → Int),
    ∀ x, Fiber code x → decode (status x) (meter x) = x

private theorem capacity {code : Nat} (ok : code < 256) (outputs : List Int)
    (cover : ∀ x, Fiber code x → x ∈ outputs) :
    2^23 ≤ outputs.length := by
  let extra := fun x : Int => x.toNat / 256
  have all : ∀ k ∈ List.range (2^23), k ∈ outputs.map extra := by
    intro k hit
    have valid := (restore_iff ok).mpr (List.mem_range.mp hit)
    exact List.mem_map.mpr ⟨_,cover _ valid,by unfold extra restore; omega⟩
  simpa using FiniteViews.cardinality (List.nodup_range _) all

theorem possible_iff {code : Nat} (ok : code < 256) (tags : Nat) :
    Possible code tags ↔ 2^23 ≤ tags := by
  constructor
  · rintro ⟨meter,decode,recovers⟩
    let label := fun i => if h : i < tags then decode code ⟨i,h⟩ else 0
    have bound : 2^23 ≤ ((List.range tags).map label).length := by
      apply capacity ok
      intro x valid
      have eq := recovers x valid
      rw [valid.2.2] at eq
      refine List.mem_map.mpr ⟨_,List.mem_range.mpr (meter x).isLt,?_⟩
      simpa [label,(meter x).isLt] using eq
    simpa using bound
  · intro bound
    let meter := fun x : Int => (⟨(x.toNat % 2^31) / 256,by omega⟩ : Fin tags)
    refine ⟨meter,fun low t => restore low t.val,?_⟩
    intro x valid
    have lt : x.toNat < 2^31 := by unfold Fiber at valid; omega
    simp only [meter,valid.2.2,Nat.mod_eq_of_lt lt]
    exact (split valid).2

theorem bits_iff {code : Nat} (ok : code < 256) (bits : Nat) :
    Possible code (2^bits) ↔ 23 ≤ bits :=
  (possible_iff ok _).trans (Nat.pow_le_pow_iff_right (by decide))

/-- Allow arbitrary yes/no questions about the hidden integer. A later
question may depend on all previous answers. Leaves may stop early. -/
inductive Questions : Nat → Type
  | done {k} (answer : Int) : Questions k
  | ask {k} (test : Int → Bool) (yes no : Questions k) : Questions (k+1)

def Questions.read {k : Nat} : Questions k → Int → Int
  | .done v,_ => v
  | .ask test yes no,x => if test x then yes.read x else no.read x

private theorem leaves {k : Nat} (tree : Questions k) :
    ∃ outputs : List Int, outputs.length ≤ 2^k ∧ ∀ x, tree.read x ∈ outputs := by
  induction tree with
  | done v => exact ⟨[v],Nat.two_pow_pos _,fun _ => List.mem_cons_self ..⟩
  | ask test yes no a b =>
    obtain ⟨ys,small,first⟩ := a
    obtain ⟨ns,short,second⟩ := b
    refine ⟨ys ++ ns,?_,?_⟩
    · rw [List.length_append,Nat.pow_succ]; omega
    · intro x
      rw [Questions.read,List.mem_append]
      split
      · exact .inl (first x)
      · exact .inr (second x)

private theorem ask_bits (k : Nat) (meter : Int → Nat) (decode : Nat → Int) :
    ∃ tree : Questions k, ∀ x, meter x < 2^k → tree.read x = decode (meter x) := by
  induction k generalizing meter decode with
  | zero =>
    refine ⟨.done (decode 0),?_⟩
    intro x fit
    rw [Questions.read,show meter x = 0 by omega]
  | succ k ih =>
    obtain ⟨yes,a⟩ := ih (fun x => meter x / 2) (fun j => decode (2*j+1))
    obtain ⟨no,b⟩ := ih (fun x => meter x / 2) (fun j => decode (2*j))
    refine ⟨.ask (fun x => decide (meter x % 2 = 1)) yes no,?_⟩
    intro x fit
    rw [Nat.pow_succ] at fit
    simp only [Questions.read,decide_eq_true_eq]
    split
    · rw [a x (by omega)]; congr 1; omega
    · rw [b x (by omega)]; congr 1; omega

theorem adaptive_iff {code : Nat} (ok : code < 256) (k : Nat) :
    (∃ tree : Questions k, ∀ x, Fiber code x → tree.read x = x) ↔ 23 ≤ k := by
  constructor
  · rintro ⟨tree,exact⟩
    obtain ⟨outputs,le,cover⟩ := leaves tree
    apply (Nat.pow_le_pow_iff_right (by decide : 1 < (2:Nat))).mp
    apply Nat.le_trans _ le
    apply capacity ok outputs
    intro x valid
    simpa [exact x valid] using cover x
  · intro enough
    obtain ⟨tree,read⟩ := ask_bits k (fun x => x.toNat / 256) (restore code)
    refine ⟨tree,?_⟩
    intro x valid
    have fit := Nat.lt_of_lt_of_le (split valid).1
      ((Nat.pow_le_pow_iff_right (by decide : 1 < (2:Nat))).mpr enough)
    exact (read x fit).trans (split valid).2

/-- If only equality to one fixed baseline is asked, one extra bit is
necessary and sufficient even when the low byte already agrees. -/
theorem equality_iff (base : Int) (fit : 0 ≤ base ∧ base < 2^31) (k : Nat) :
    (∃ tree : Questions k, ∀ x, Fiber (status base) x →
      (tree.read x = 1 ↔ x = base)) ↔ 1 ≤ k := by
  constructor
  · rintro ⟨tree,exact⟩
    cases k with
    | succ => omega
    | zero =>
      cases tree with
      | done answer =>
        have good : answer = 1 := (exact base ⟨fit.1,fit.2,rfl⟩).mpr rfl
        have zero := (exact _ ((restore_iff (status_lt base) (tag := 0)).mpr
          (by decide))).mp good
        have one := (exact _ ((restore_iff (status_lt base) (tag := 1)).mpr
          (by decide))).mp good
        unfold restore at zero one
        omega
  · intro enough
    cases k with
    | zero => omega
    | succ =>
      refine ⟨.ask (fun x => decide (x = base)) (.done 1) (.done 0),?_⟩
      intro x _
      by_cases eq : x = base <;> simp [Questions.read,eq]

end AbiLean.HeaderExit
