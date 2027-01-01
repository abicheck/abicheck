/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.OriginReceipt

/-!
# Recover the required object's key from the annotated lines

A successful search ends with the owner block. An accepted ordinary
line cannot add another close. The lexical premise matters because
alignment alone also admits malformed lines rejected by the lexer.
-/
namespace AbiLean.OriginLast
open DiscoverStrace (lex anon Token)
open OriginTrace (Row picked ordinary)
open OriginReceipt (rows Keys)
open OwnerPath (select Search)
open RelayFiles (File)
open DiscoverFormat (Context need)
open OwnerPlacement (Bases)

set_option maxRecDepth 4096
set_option maxHeartbeats 400000

private theorem lead {s pre : String} (positive : 0 < pre.toSubstring.bsize)
    (hit : s.startsWith pre = true) : s.get 0 = pre.get 0 := by
  change Substring.beq (s.toSubstring.take pre.length) pre.toSubstring = true at hit
  rw [Substring.beq,Bool.and_eq_true,beq_iff_eq] at hit
  obtain ⟨size,same⟩ := hit
  rw [size] at same
  change s.substrEq 0 pre 0 pre.toSubstring.bsize = true at same
  rw [String.substrEq,Bool.and_eq_true] at same
  obtain ⟨_,go⟩ := same
  rw [String.substrEq.loop,dif_pos (by change 0 < 0 + pre.toSubstring.bsize; omega)] at go
  exact eq_of_beq (Bool.and_eq_true_iff.mp go).1

private theorem starts (tail : String) : ("close(" ++ tail).startsWith "close(" = true := by
  let s := "close(" ++ tail
  have enough : 6 ≤ s.endPos.byteIdx := by
    change 6 ≤ tail.utf8ByteSize + 1 + 1 + 1 + 1 + 1 + 1
    omega
  have forward (i : Nat) (lt : i < 6) :
      s.toSubstring.next ⟨i⟩ = s.next ⟨i⟩ := by
    rw [String.toSubstring,Substring.next]
    dsimp only
    rw [show (⟨0⟩ : String.Pos) + (⟨i⟩ : String.Pos) = (⟨i⟩ : String.Pos) from congrArg String.Pos.mk (Nat.zero_add i)]
    split
    · rename_i eq
      have wrong := congrArg String.Pos.byteIdx eq
      change i = s.endPos.byteIdx at wrong
      omega
    · rfl
  have endAt : s.toSubstring.nextn 6 0 = ⟨6⟩ := by
    change s.toSubstring.next (s.toSubstring.next (s.toSubstring.next
      (s.toSubstring.next (s.toSubstring.next (s.toSubstring.next ⟨0⟩))))) = ⟨6⟩
    rw [show s.toSubstring.next ⟨0⟩ = ⟨1⟩ from forward 0 (by decide),
        show s.toSubstring.next ⟨1⟩ = ⟨2⟩ from forward 1 (by decide),
        show s.toSubstring.next ⟨2⟩ = ⟨3⟩ from forward 2 (by decide),
        show s.toSubstring.next ⟨3⟩ = ⟨4⟩ from forward 3 (by decide),
        show s.toSubstring.next ⟨4⟩ = ⟨5⟩ from forward 4 (by decide),
        show s.toSubstring.next ⟨5⟩ = ⟨6⟩ from forward 5 (by decide)]
  have sub : s.toSubstring.take 6 = (⟨s,0,⟨6⟩⟩ : Substring) := by
    change Substring.mk s 0 ((0 : String.Pos) + s.toSubstring.nextn 6 0) = _
    rw [endAt]
    rfl
  change Substring.beq (s.toSubstring.take 6) "close(".toSubstring = true
  rw [sub,Substring.beq,Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change s.substrEq 0 "close(" 0 6 = true
  rw [String.substrEq,Bool.and_eq_true,Bool.and_eq_true]
  refine ⟨⟨decide_eq_true enough,by decide⟩,?_⟩
  change String.substrEq.loop s "close(" ⟨0⟩ ⟨0⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_pos (by decide),Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change String.substrEq.loop s "close(" ⟨1⟩ ⟨1⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_pos (by decide),Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change String.substrEq.loop s "close(" ⟨2⟩ ⟨2⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_pos (by decide),Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change String.substrEq.loop s "close(" ⟨3⟩ ⟨3⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_pos (by decide),Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change String.substrEq.loop s "close(" ⟨4⟩ ⟨4⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_pos (by decide),Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change String.substrEq.loop s "close(" ⟨5⟩ ⟨5⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_pos (by decide),Bool.and_eq_true]
  refine ⟨rfl,?_⟩
  change String.substrEq.loop s "close(" ⟨6⟩ ⟨6⟩ ⟨6⟩ = true
  rw [String.substrEq.loop,dif_neg (by decide)]

attribute [local irreducible] String.startsWith

private theorem not_prefix {s pre : String} (start : s.get 0 = 'c')
    (pos : 0 < pre.toSubstring.bsize) (diff : pre.get 0 ≠ 'c') :
    s.startsWith pre = false :=
  Bool.eq_false_iff.mpr fun hit => diff ((lead pos hit).symm.trans start)

private def ValidLine (s : String) := s = "" ∨ ∃ tok, lex s = some tok

private theorem other {s : String} (pipe : Nat) (valid : ValidLine s)
    (skip : picked s = none) : (ordinary pipe s).get 0 ≠ 'c' := by
  intro head
  unfold ordinary at head
  split at head
  · exact (by decide : 'w' ≠ 'c') head
  split at head
  · exact (by decide : 'o' ≠ 'c') head
  rcases valid with rfl | ⟨tok,line⟩
  · exact (by decide : "".get 0 ≠ 'c') head
  have no (p : String) (pos : 0 < p.toSubstring.bsize) (diff : p.get 0 ≠ 'c') :=
    not_prefix head pos diff
  have literal : lex s = some .literal := by
    have simple : lex s =
        (if s.isEmpty || s.contains '\r' then none else some .literal) := by
      unfold lex
      rw [if_neg (Bool.eq_false_iff.mp (no anon (by decide) (by decide)))]
      split
      · rfl
      · rw [if_neg (Bool.eq_false_iff.mp (no "writev(" (by decide) (by decide))),
          if_neg (Bool.eq_false_iff.mp (no "mprotect(" (by decide) (by decide))),
          if_neg (by rw [no "exit(" (by decide) (by decide),
            no "exit_group(" (by decide) (by decide)]; decide),
          if_neg (Bool.eq_false_iff.mp (no "mmap(NULL, " (by decide) (by decide)))]
        rfl
    rw [simple] at line ⊢
    split at line
    · contradiction
    · rename_i ok; exact if_neg ok
  have initial : s.data.head? = some 'c' := by
    rcases s with ⟨_|⟨d,tail⟩⟩
    · exact ((by decide : "".get 0 ≠ 'c') head).elim
    · exact congrArg some (show d = 'c' from head)
  have kept : OriginPlan.keep (some s) = true := by simp [OriginPlan.keep,initial]
  rw [picked,OriginTrace.fileOp,literal] at skip
  change Option.filter OriginPlan.keep (some (some s)) = none at skip
  simp [Option.filter,kept] at skip

private theorem valid {b : Bases} {ev : AliasModel.Event} {ss : List String}
    {items : List DiscoverStrace.Item} (trace : DiscoverStrace.Lines b ev ss items) :
    ∀ s ∈ ss, ValidLine s := by
  have token {s a} (h : DiscoverStrace.Record b ev s a) : ValidLine s :=
    let ⟨tok,ok,_⟩ := h
    .inr ⟨tok,ok⟩
  induction trace with
  | last ok =>
    intro s hit
    rcases List.mem_cons.mp hit with rfl | tail
    · exact token ok
    · exact .inl (List.mem_singleton.mp tail)
  | ignore ok _ ih | keep ok _ ih =>
    exact List.forall_mem_cons.mpr ⟨token ok,ih⟩

private theorem filtered {pipe : Nat} {ss raw : List String} {rs : List Row}
    (test : String → Bool) (only : ∀ s, test s = true → s.get 0 = 'c')
    (good : ∀ s ∈ ss, ValidLine s) (aligned : OriginTrace.Lines pipe ss rs raw) :
    raw.filter test = (rs.map Row.actual).filter test := by
  induction aligned with
  | nil => rfl
  | @other s ss rs raw skip tail ih =>
    obtain ⟨ok,rest⟩ := List.forall_mem_cons.mp good
    have no : test (ordinary pipe s) ≠ true := fun eq => other pipe ok skip (only _ eq)
    rw [List.filter_cons,if_neg no,ih rest]
  | file _ _ ih =>
    rw [List.map_cons,List.filter_cons,List.filter_cons,ih (List.forall_mem_cons.mp good).2]

variable {c : Context} {s : Search} {pre : Option File} {b : Bases} {keys : Keys}
  {pipe : Nat} {ss raw : List String} {f : File} {ev : AliasModel.Event}
  {items : List DiscoverStrace.Item}

private theorem last_test (test : String → Bool)
    (only : ∀ a, test a = true → a.get 0 = 'c')
    (keep : ∀ k, test (OriginTag.close k) = true)
    (hit : select s need = some f)
    (trace : DiscoverStrace.Lines b ev ss items)
    (aligned : OriginTrace.Lines pipe ss (rows c s pre b keys) raw) :
    (raw.filter test).getLast? = some (OriginTag.close (keys .owner)) := by
  rw [filtered test only (valid trace) aligned]
  have tail : ∃ before, (rows c s pre b keys).map Row.actual =
      before ++ [OriginTag.close (keys .owner)] := by
    rw [rows,OriginPlan.sites,hit,Option.isSome_some,if_pos rfl,List.flatMap_append,
      List.map_append]
    generalize List.map Row.actual (List.flatMap _ _) = front
    exact ⟨front ++ (((OriginReceipt.block c s b keys .owner).map Row.actual).take 3),
      by rw [List.append_assoc]; rfl⟩
  obtain ⟨before,eq⟩ := tail
  rw [eq,List.filter_append,List.filter_cons,if_pos (keep _),List.filter_nil,
    List.getLast?_concat]

theorem last_c (hit : select s need = some f)
    (trace : DiscoverStrace.Lines b ev ss items)
    (aligned : OriginTrace.Lines pipe ss (rows c s pre b keys) raw) :
    (raw.filter (fun line => line.get 0 == 'c')).getLast? = some (OriginTag.close (keys .owner)) :=
  last_test _ (fun _ => eq_of_beq) (fun _ => rfl) hit trace aligned

theorem last (hit : select s need = some f)
    (trace : DiscoverStrace.Lines b ev ss items)
    (aligned : OriginTrace.Lines pipe ss (rows c s pre b keys) raw) :
    (raw.filter (fun line => line.startsWith "close(")).getLast? =
      some (OriginTag.close (keys .owner)) := by
  refine last_test (fun line => line.startsWith "close(") ?_ ?_ hit trace aligned
  · exact fun _ ok => lead (pre := "close(") (by decide) ok
  · intro k
    have eq : OriginTag.close k = "close(" ++ ("3" ++ OriginTag.tag k ++ ") = 0") := rfl
    rw [eq]
    exact starts _

/-- The two proposed explanations may use different hosts, search
paths, tags on earlier files, placements and plain traces. Agreement
of the annotated lines alone pins down the selected owner's key. -/
theorem unique {c' : Context} {s' : Search} {pre' : Option File} {b' : Bases}
    {keys' : Keys} {pipe' : Nat} {ss' : List String} {f' : File}
    {ev' : AliasModel.Event} {items' : List DiscoverStrace.Item}
    (hit : select s need = some f)
    (trace : DiscoverStrace.Lines b ev ss items)
    (aligned : OriginTrace.Lines pipe ss (rows c s pre b keys) raw)
    (hit' : select s' need = some f')
    (trace' : DiscoverStrace.Lines b' ev' ss' items')
    (aligned' : OriginTrace.Lines pipe' ss' (rows c' s' pre' b' keys') raw) :
    keys .owner = keys' .owner :=
  OriginTag.injective (Option.some.inj ((last hit trace aligned).symm.trans
    (last hit' trace' aligned')))

end AbiLean.OriginLast
