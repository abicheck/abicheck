/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.AliasAgreement
import AbiLean.AliasBytes
import AbiLean.FiniteViews

/-!
# Observations with the data address hidden

A fault retains the call site, instruction offset, first denied byte
index, and reason. A fault in the second call also retains the first
returned word. Success retains both words and the computed exit byte.
The upper bound holds for every host. Sharpness needs joint reachability.
-/
namespace AbiLean.AliasViews
open AliasFiles (Host)
open AliasModel (Domain Seen Event inspect success)
open PageModel (Mode)
open PageRead (Denial)
open RelayFiles (File)
open FiniteViews (Views)

def Attained (h : Host) (e : Event) := ∃ c m, Seen h c m e

inductive View where
  | dependency
  | version
  | missingPeer
  | missingSlot
  | first (pc index : Nat) (reason : Denial)
  | second (x pc index : Nat) (reason : Denial)
  | returned (x y status : Nat)
  deriving Repr, DecidableEq

def view : Event → View
  | .dependency => .dependency
  | .version => .version
  | .missingPeer => .missingPeer
  | .missingSlot => .missingSlot
  | .first pc _ k r => .first pc k r
  | .second x pc _ k r => .second x pc k r
  | .returned x y s => .returned x y s

def reason : Denial → Nat
  | .protectedPage => 0
  | .unmapped => 1

def code : Event → Nat
  | .dependency => 0
  | .version => 1
  | .missingPeer => 2
  | .missingSlot => 3
  | .first pc _ k r => (if pc = 7 then 4 else 6 + 2*k) + reason r
  | .second x _ _ k r => 14 + 8*x + 2*k + reason r
  | .returned x y _ => 14 + 8*2^32 + 2^32*x + y

def limit := 2^64 + 8*2^32 + 14

/-- Decode on the bounded range. The exit byte is determined by the words. -/
def decode (j : Nat) : View :=
  let why := if j % 2 = 0 then Denial.protectedPage else Denial.unmapped
  if j = 0 then .dependency
  else if j = 1 then .version
  else if j = 2 then .missingPeer
  else if j = 3 then .missingSlot
  else if j < 6 then .first 7 0 why
  else if j < 14 then .first 10 ((j-6)/2) why
  else if j < 14 + 8*2^32 then .second ((j-14)/8) 10 ((j-14)%8/2) why
  else
    let n := j - (14 + 8*2^32)
    let x := n / 2^32
    let y := n % 2^32
    .returned x y (NeededMachine.result x y % 256)

variable {h : Host} {e e' : Event}

private theorem first_ok (addr k : Nat) (r : Denial) (fit : k < 4) :
    let a := Event.first 10 addr k r
    code a < limit ∧ decode (code a) = view a := by
  cases r <;> simp (disch := omega) only [code,view,decode,reason,limit,if_pos,if_neg,
    View.first.injEq,true_and,and_true] <;> omega

private theorem second_ok (x addr k : Nat) (r : Denial) (small : x < 2^32) (fit : k < 4) :
    let a := Event.second x 10 addr k r
    code a < limit ∧ decode (code a) = view a := by
  cases r <;> simp (disch := omega) only [code,view,decode,reason,limit,if_pos,if_neg,
    View.second.injEq,true_and,and_true] <;> omega

private theorem returned_ok (x y : Nat) (left : x < 2^32) (right : y < 2^32) :
    code (success x y) < limit ∧ decode (code (success x y)) = view (success x y) := by
  have top : (14 + 8*2^32 + 2^32*x + y - (14 + 8*2^32)) / 2^32 = x := by omega
  have low : (14 + 8*2^32 + 2^32*x + y - (14 + 8*2^32)) % 2^32 = y := by omega
  simp (disch := omega) only [code,view,decode,success,top,low,if_pos,if_neg,limit,and_true]
  omega

theorem recover (a : Attained h e) : code e < limit ∧ decode (code e) = view e := by
  obtain ⟨_,_,obs⟩ := a
  cases obs with
  | ran _ _ _ _ access =>
    cases access with
    | @slot r _ => cases r <;> decide
    | first _ denied => exact first_ok _ _ _ denied.1
    | second _ _ left denied => exact second_ok _ _ _ _ (AliasBytes.fits left) denied.1
    | returned _ _ left _ right => exact returned_ok _ _ (AliasBytes.fits left) (AliasBytes.fits right)
  | _ => decide

theorem code_lt (a : Attained h e) : code e < limit := (recover a).1

private def eraseAddress : View → Event
  | .dependency => .dependency
  | .version => .version
  | .missingPeer => .missingPeer
  | .missingSlot => .missingSlot
  | .first pc k r => .first pc 0 k r
  | .second x pc k r => .second x pc 0 k r
  | .returned x y s => .returned x y s

private theorem erase_code (e : Event) : code (eraseAddress (view e)) = code e := by
  cases e <;> rfl

theorem code_iff (a : Attained h e) (b : Attained h e') :
    code e = code e' ↔ view e = view e' := by
  constructor
  · intro eq
    rw [← (recover a).2,← (recover b).2,eq]
  · intro eq
    rw [← erase_code e,← erase_code e',eq]

abbrev Input := Option File × Mode
abbrev Legal (h : Host) (i : Input) := Domain h i.1

def Shows (h : Host) (i : Input) (v : View) := ∃ e, Seen h i.1 i.2 e ∧ view e = v

def Covers (h : Host) (xs : Input → Prop) (ss : List Input) :=
  (∀ i ∈ ss, xs i) ∧ ∀ v, Views (Shows h) xs v ↔ Views (Shows h) (· ∈ ss) v

/-- Existence of representatives for arbitrary subsets of installations.
The theorem does not materialize a list of size 2^64. -/
theorem choose (h : Host) (xs : Input → Prop) :
    ∃ ss, ss.length ≤ limit ∧ Covers h xs ss := by
  let reports := fun (i : Input) k => ∃ e, Seen h i.1 i.2 e ∧ code e = k
  obtain ⟨ss,len,sub,cover⟩ := FiniteViews.choose_views reports xs (List.range limit)
  refine ⟨ss,by simpa using len,sub,?_⟩
  intro v
  constructor
  · rintro ⟨i,hi,t,seen,rfl⟩
    have a : Attained h t := ⟨_,_,seen⟩
    obtain ⟨j,hj,w,seen',eq⟩ := cover _ (List.mem_range.mpr (code_lt a))
      ⟨i,hi,t,seen,rfl⟩
    exact ⟨j,hj,w,seen',(code_iff ⟨_,_,seen'⟩ a).mp eq⟩
  · rintro ⟨i,hi,obs⟩
    exact ⟨i,sub i hi,obs⟩

def Onto (h : Host) := ∀ j < limit, ∃ e, Attained h e ∧ code e = j

theorem lower (onto : Onto h) {ss : List Input}
    (upper : Covers h (Legal h) ss) : limit ≤ ss.length := by
  let emitted := fun (i : Input) => (inspect h i.1 i.2).map code
  have len : ((List.range limit).map some).length ≤ (ss.map emitted).length := by
    apply FiniteViews.cardinality
    · exact List.pairwise_map.mpr ((List.nodup_range (n := limit)).imp
        (fun ne eq => ne (Option.some.inj eq)))
    intro k mem
    obtain ⟨j,lt,rfl⟩ := List.mem_map.mp mem
    obtain ⟨e,⟨c,m,seen⟩,eq⟩ := onto j (List.mem_range.mp lt)
    obtain ⟨i,hit,t,seen',same⟩ := (upper.2 _).mp ⟨(c,m),seen.domain,e,seen,rfl⟩
    have he := (code_iff ⟨_,_,seen'⟩ ⟨_,_,seen⟩).mpr same
    exact List.mem_map.mpr ⟨i,hit,by simp [emitted,seen'.checked,he,eq]⟩
  simpa using len

theorem minimum (onto : Onto h) :
    (∃ ss, Covers h (Legal h) ss ∧ ss.length = limit) ∧
    ∀ ss, Covers h (Legal h) ss → limit ≤ ss.length := by
  obtain ⟨ss,le,cover⟩ := choose h (Legal h)
  exact ⟨⟨ss,cover,Nat.le_antisymm le (lower onto cover)⟩,fun _ => lower onto⟩

end AbiLean.AliasViews
