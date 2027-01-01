/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.PageBound
import AbiLean.DataBound

/-!
# Representative installations when virtual addresses are hidden

The view records the failing read, first denied index and cause. It
distinguishes all loader failures. Successful observations either
retain both words and exit, or just exit. A candidate is always paired
with one policy for the entire execution.
-/
namespace AbiLean.PageViews
open PageModel (Domain Seen Mode Event inspect)
open DataFiles (Host)
open RelayFiles (File)
open PageBound (Attained)
open FiniteViews (Views)

inductive Detail where
  | pair
  | exit
  deriving DecidableEq, Repr

inductive View where
  | dependency
  | version
  | symbol
  | fault (pc index : Nat) (reason : PageRead.Denial)
  | pair (x y status : Nat)
  | exit (status : Nat)
  deriving DecidableEq, Repr

def view (detail : Detail) : Event → View
  | .dependency => .dependency
  | .version => .version
  | .symbol => .symbol
  | .ran (.fault pc _ k reason) => .fault pc k reason
  | .ran (.returned x y status) =>
    match detail with
    | .pair => .pair x y status
    | .exit => .exit status

def reason : PageRead.Denial → Nat
  | .protectedPage => 0
  | .unmapped => 1

def faultCode (pc k : Nat) (r : PageRead.Denial) :=
  (if pc = 7 then 3 else 5+2*k) + reason r

def code (detail : Detail) : Event → Nat
  | .dependency => 0
  | .version => 1
  | .symbol => 2
  | .ran (.fault pc _ k r) => faultCode pc k r
  | .ran (.returned x _ _) => 13 + (if detail = .pair then x else x % 16)

def limit : Detail → Nat
  | .pair => 2^32 + 13
  | .exit => 29

variable {h : Host} {e e' : Event} {detail : Detail}
  {pc addr k x y s : Nat} {r : PageRead.Denial}

private theorem fault_bounds (a : Attained h (.ran (.fault pc addr k r))) :
    3 ≤ faultCode pc k r ∧ faultCode pc k r < 13 := by
  have ranges := PageBound.fault_cases a
  cases r <;> simp only [faultCode,reason] <;> split <;> omega

theorem code_lt (detail : Detail) (a : Attained h e) : code detail e < limit detail := by
  cases e with
  | ran out =>
    cases out with
    | fault => have := (fault_bounds a).2; cases detail <;> simp [code,limit] <;> omega
    | returned =>
      have := PageBound.word_lt a
      cases detail <;> simp [code,limit] <;> omega
  | _ => cases detail <;> decide

private theorem fault_inj {pc' addr' k' : Nat} {r' : PageRead.Denial}
    (a : Attained h (.ran (.fault pc addr k r)))
    (b : Attained h (.ran (.fault pc' addr' k' r'))) :
    faultCode pc k r = faultCode pc' k' r' ↔ pc = pc' ∧ k = k' ∧ r = r' := by
  have rule := PageBound.fault_cases a
  have rule' := PageBound.fault_cases b
  cases r <;> cases r' <;> simp [faultCode,reason] <;> split <;> split <;> omega

private theorem return_codes {z v t : Nat}
    (a : Attained h (.ran (.returned x y s)))
    (b : Attained h (.ran (.returned z v t))) :
    code detail (.ran (.returned x y s)) = code detail (.ran (.returned z v t)) ↔
      view detail (.ran (.returned x y s)) = view detail (.ran (.returned z v t)) := by
  cases PageBound.fixed_second a b
  obtain ⟨_,rfl⟩ := PageBound.returns a
  obtain ⟨_,rfl⟩ := PageBound.returns b
  cases detail with
  | pair =>
    simp [code,view]
    intro same
    rw [same]
  | exit => simp [code,view,DataBound.exit_iff]

theorem code_iff (a : Attained h e) (b : Attained h e') :
    code detail e = code detail e' ↔ view detail e = view detail e' := by
  cases e <;> cases e' <;> try (first | cases ‹PageCPU.Outcome› | skip)
  all_goals try cases ‹PageCPU.Outcome›
  all_goals first
    | exact return_codes a b
    | exact (fault_inj a b).trans (by simp [view])
    | have low := fault_bounds a; cases detail <;> simp [code,view] <;> omega
    | have low := fault_bounds b; cases detail <;> simp [code,view] <;> omega
    | cases detail <;> simp [code,view] <;> omega

abbrev Input := Option File × Mode
abbrev Legal (h : Host) (i : Input) := Domain h i.1

def Shows (h : Host) (detail : Detail) (i : Input) (v : View) :=
  ∃ e, Seen h i.1 i.2 e ∧ view detail e = v

def Covers (h : Host) (detail : Detail) (xs : Input → Prop) (ss : List Input) :=
  (∀ i ∈ ss, xs i) ∧
  ∀ v, Views (Shows h detail) xs v ↔ Views (Shows h detail) (· ∈ ss) v

theorem choose (h : Host) (detail : Detail) (xs : Input → Prop) :
    ∃ ss, ss.length ≤ limit detail ∧ Covers h detail xs ss := by
  let reports := fun (i : Input) k => ∃ e, Seen h i.1 i.2 e ∧ code detail e = k
  obtain ⟨ss,len,sub,cover⟩ := FiniteViews.choose_views reports xs (List.range (limit detail))
  refine ⟨ss,by simpa using len,sub,?_⟩
  intro v
  constructor
  · rintro ⟨i,hi,t,seen,rfl⟩
    have a : Attained h t := ⟨_,_,seen⟩
    obtain ⟨j,hj,w,seen',eq⟩ := cover _ (List.mem_range.mpr (code_lt detail a))
      ⟨i,hi,t,seen,rfl⟩
    exact ⟨j,hj,w,seen',(code_iff ⟨_,_,seen'⟩ a).mp eq⟩
  · rintro ⟨i,hi,obs⟩
    exact ⟨i,sub i hi,obs⟩

def Onto (h : Host) (detail : Detail) :=
  ∀ j < limit detail, ∃ e, Attained h e ∧ code detail e = j

theorem lower (onto : Onto h detail) {ss : List Input}
    (upper : Covers h detail (Legal h) ss) : limit detail ≤ ss.length := by
  let emitted := fun (i : Input) => (inspect h i.1 i.2).map (code detail)
  have len : ((List.range (limit detail)).map some).length ≤ (ss.map emitted).length := by
    apply FiniteViews.cardinality
    · exact List.pairwise_map.mpr ((List.nodup_range (n := limit detail)).imp
        (fun ne eq => ne (Option.some.inj eq)))
    intro k mem
    obtain ⟨j,lt,rfl⟩ := List.mem_map.mp mem
    obtain ⟨e,⟨c,m,seen⟩,eq⟩ := onto j (List.mem_range.mp lt)
    have good := PageModel.domain_iff.mpr ⟨_,seen.checked⟩
    obtain ⟨i,hit,t,seen',same⟩ := (upper.2 _).mp ⟨(c,m),good,e,seen,rfl⟩
    have he := (code_iff ⟨_,_,seen'⟩ ⟨_,_,seen⟩).mpr same
    exact List.mem_map.mpr ⟨i,hit,by simp [emitted,seen'.checked,he,eq]⟩
  simpa using len

theorem minimum (onto : Onto h detail) :
    (∃ ss, Covers h detail (Legal h) ss ∧ ss.length = limit detail) ∧
    ∀ ss, Covers h detail (Legal h) ss → limit detail ≤ ss.length := by
  obtain ⟨ss,le,cover⟩ := choose h detail (Legal h)
  exact ⟨⟨ss,cover,Nat.le_antisymm le (lower onto cover)⟩,fun _ => lower onto⟩

end AbiLean.PageViews
