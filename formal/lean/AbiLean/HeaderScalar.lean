/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderPrint
import AbiLean.HeaderExit

/-!
# Every value in the exit-byte ambiguity bound has a raw header

A single fixed client reads a scalar from the local declaration macro.
Only the decimal literal varies. The round trip below accounts for Lean
4.15's byte-position string scanner, including the zero literal.
-/
namespace AbiLean.HeaderScalar
open HeaderLex HeaderText HeaderPrint HeaderRaw
open SourceProjection (Env Use)

private def digitValue (n : Nat) (c : Char) := n * 10 + (c.toNat - '0'.toNat)

private def Decimal (c : Char) := ∃ i : Fin 10, c = i.val.digitChar

private theorem digitProps {c : Char} (h : Decimal c) :
    c.isDigit = true ∧ group c.toNat.toUInt8 = .word ∧
      Char.ofNat c.toNat.toUInt8.toNat = c ∧ c ≠ '\n' := by
  have check : ∀ i : Fin 10, let c := i.val.digitChar
    c.isDigit = true ∧ group c.toNat.toUInt8 = .word ∧
      Char.ofNat c.toNat.toUInt8.toNat = c ∧ c ≠ '\n' := by decide +kernel
  obtain ⟨i,rfl⟩ := h
  exact check i

private theorem digits (fuel n : Nat) (more : n < fuel) (acc : List Char)
    (ok : ∀ c ∈ acc, Decimal c) :
    let cs := Nat.toDigitsCore 10 fuel n acc
    cs ≠ [] ∧ (∀ c ∈ cs, Decimal c) ∧ cs.foldl digitValue 0 = acc.foldl digitValue n := by
  induction fuel generalizing n acc with
  | zero => omega
  | succ fuel ih =>
    have dec : Decimal (n%10).digitChar := ⟨⟨n%10,by omega⟩,rfl⟩
    have update (k : Nat) : digitValue k (n%10).digitChar = k*10 + n%10 := by
      have get : ∀ i : Fin 10, i.val.digitChar.toNat - '0'.toNat = i.val := by decide +kernel
      unfold digitValue
      rw [get ⟨n%10,by omega⟩]
    have all : ∀ c ∈ (n%10).digitChar :: acc, Decimal c := by simpa [dec] using ok
    rw [Nat.toDigitsCore]
    split
    · exact ⟨by simp,all,by rw [List.foldl_cons,update,show 0*10 + n%10 = n by omega]⟩
    · obtain ⟨present,every,value⟩ := ih (n/10) (by omega) _ all
      rw [List.foldl_cons,update,show n/10*10 + n%10 = n by omega] at value
      exact ⟨present,every,value⟩

private abbrev width := String.utf8ByteSize.go

private theorem width_add (a b : List Char) : width (a ++ b) = width a + width b := by
  induction a with
  | nil => simp [width,String.utf8ByteSize.go]
  | cons x xs ih =>
    change width (xs ++ b) + x.utf8Size = width xs + x.utf8Size + width b
    omega

private theorem get (pre rest : List Char) (c : Char) (i p : String.Pos)
    (hit : p.byteIdx = i.byteIdx + width pre) :
    String.utf8GetAux (pre ++ c :: rest) i p = c := by
  induction pre generalizing i with
  | nil =>
    have : i = p := String.Pos.ext hit.symm
    subst i
    simp [String.utf8GetAux]
  | cons b pre ih =>
    change p.byteIdx = i.byteIdx + (width pre + b.utf8Size) at hit
    have pos := b.utf8Size_pos
    have ne : i ≠ p := by intro eq; subst p; omega
    rw [List.cons_append,String.utf8GetAux,if_neg ne]
    apply ih
    change p.byteIdx = i.byteIdx + b.utf8Size + width pre
    omega

private theorem scan (s : String) (pre rest : List Char) (chars : s.data = pre ++ rest)
    (i : String.Pos) (whereAt : i.byteIdx = width pre) (acc : Nat)
    (all : ∀ c ∈ rest, Decimal c) :
    String.anyAux s s.endPos (fun c => !c.isDigit) i = false ∧
    String.foldlAux digitValue s s.endPos i acc = rest.foldl digitValue acc := by
  induction rest generalizing i pre acc with
  | nil =>
    have done : ¬i < s.endPos := by
      rw [String.Pos.lt_iff,whereAt]
      change ¬ width pre < width s.data
      simp [chars]
    rw [String.anyAux.eq_1,dif_neg done,String.foldlAux.eq_1,dif_neg done]
    exact ⟨rfl,rfl⟩
  | cons c rest ih =>
    have next : i < s.endPos := by
      rw [String.Pos.lt_iff,whereAt]
      change width pre < width s.data
      rw [chars,width_add]
      change width pre < width pre + (width rest + c.utf8Size)
      have := c.utf8Size_pos
      omega
    have found : s.get i = c := by
      change String.utf8GetAux s.data 0 i = c
      rw [chars]
      exact get pre rest c _ _ (by simpa using whereAt)
    have valid := (digitProps (all c (List.mem_cons_self ..))).1
    have shifted : (s.next i).byteIdx = width (pre ++ [c]) := by
      rw [String.next,found,width_add]
      change i.byteIdx + c.utf8Size = width pre + (0 + c.utf8Size)
      omega
    have tail := ih (pre ++ [c]) (by simp [chars]) (s.next i) shifted (digitValue acc c)
      (fun _ h => all _ (List.mem_cons_of_mem _ h))
    rw [String.anyAux.eq_1,dif_pos next,String.foldlAux.eq_1,dif_pos next]
    simpa only [found,valid,Bool.not_true,Bool.false_eq_true,if_false,List.foldl_cons] using tail

theorem numeral (n : Nat) : HeaderSyntax.number (toString n) = some n := by
  obtain ⟨nonempty,all,value⟩ := digits (n+1) n (by omega) [] (by simp)
  let s := toString n
  have eq : s.data = Nat.toDigitsCore 10 (n+1) n [] := rfl
  rw [← eq] at nonempty all value
  have pos : s.isEmpty = false := by
    have h : s.endPos ≠ 0 := by
      intro zero
      have e : width s.data = 0 := congrArg String.Pos.byteIdx zero
      cases hs : s.data with
      | nil => exact nonempty hs
      | cons c cs =>
        rw [hs] at e
        change width cs + c.utf8Size = 0 at e
        have := c.utf8Size_pos
        omega
    simp [String.isEmpty,h]
  obtain ⟨only,fold⟩ := scan s [] s.data rfl 0 rfl 0 all
  have digitsOnly : s.isNat = true := by simp [String.isNat,pos,String.all,String.any,only]
  have num : s.toNat? = some n := by
    rw [String.toNat?,if_pos digitsOnly]
    exact congrArg some (fold.trans value)
  change HeaderSyntax.number s = some n
  rw [HeaderSyntax.number,num]
  simp [s]

private theorem printable_num (n : Nat) : printable (toString n) = true := by
  obtain ⟨nonempty,all,_⟩ := digits (n+1) n (by omega) [] (by simp)
  let s := toString n
  have eq : s.toList = Nat.toDigitsCore 10 (n+1) n [] := rfl
  rw [← eq] at all nonempty
  have noLF : s ≠ "\n" := by
    intro h
    rw [h] at all
    exact (digitProps (all '\n' (List.mem_cons_self ..))).2.2.2 rfl
  have decode : text (bytes s) = s := by
    unfold text bytes
    rw [List.map_map]
    have round : s.toList.map (fun c => Char.ofNat c.toNat.toUInt8.toNat) =
        s.toList.map id := List.map_congr_left fun c mem => (digitProps (all c mem)).2.2.1
    rw [show (fun b : UInt8 => Char.ofNat b.toNat) ∘ (fun c : Char => c.toNat.toUInt8) =
        (fun c => Char.ofNat c.toNat.toUInt8.toNat) by rfl,round,List.map_id]
    rfl
  change printable s = true
  rw [printable,decode,bytes]
  cases h : s.toList with
  | nil => contradiction
  | cons c cs =>
    rw [h] at all
    have first := (digitProps (all c (List.mem_cons_self ..))).2.1
    have rest : (cs.map (·.toNat.toUInt8)).all letter = true := by
      apply List.all_eq_true.mpr
      intro b mem
      obtain ⟨z,hz,rfl⟩ := List.mem_map.mp mem
      simp [letter,(digitProps (all z (List.mem_cons_of_mem _ hz))).2.1]
    simp [noLF,first,rest]

private def line (n : Nat) :=
  ["#","define","LOCAL","const","int","cfg","=",toString n,";"]

def file (n : Nat) := spell (line n) ++ [10]

def root : Use := ⟨"cfg",[]⟩

def env (n : Nat) : Env := [("cfg",.integer n)]

theorem file_ok {n : Nat} (fit : n < 2^31) : File (file n) (env n) := by
  have printableLine : (line n).all printable = true := by
    rw [line]
    simp only [List.all_cons,printable_num]
    decide +kernel
  have noLF : toString n ≠ "\n" := by
    have h := (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp (printable_num n)).1).1
    simpa using h
  have source : HeaderTokens (file n) (line n) := by
    refine ⟨by rw [file,List.getLast?_append]; rfl,_,lexed printableLine,frame_iff.mp ?_⟩
    simp [line,frame,cut,beforeHash,beforeLF,startsLine,noLF,eraseLines]
  let h : HeaderSyntax.Header := ⟨[],none,some ⟨.scalar,"cfg",.num n⟩⟩
  refine ⟨_,h,source,?_,?_,?_⟩
  · exact .only (.present (.decl (ty := .scalar) (name := "cfg") (rest := [])
      (.num (numeral n))))
  · exact (show ordinary "cfg" = true by decide +kernel)
  · exact ⟨⟨by simp [h],by simp [h,HeaderElab.Ordered]⟩,[],env n,.empty,
      .object (.scalar (by omega)),rfl⟩

def files (a b : Nat) : Files := ⟨render root,file a,file b⟩

theorem ready {a b : Nat} (ha : a < 2^31) (hb : b < 2^31) :
    Ready (files a b) root (env a) (env b) ∧
    Returns (env a) root a ∧ Returns (env b) root b :=
  ⟨⟨program (by decide +kernel),file_ok ha,file_ok hb⟩,
    returns_iff.mpr rfl,returns_iff.mpr rfl⟩

/-- The baseline and the client stay byte-for-byte fixed. Only the
replacement header varies. -/
def Attained (code : Nat) (x : Int) : Prop :=
  ∃ replacement e,
    Ready ⟨render root,file 0,replacement⟩ root (env 0) e ∧
    Returns (env 0) root 0 ∧ Returns e root x ∧ HeaderExit.status x = code

theorem attained_iff {code : Nat} {x : Int} :
    Attained code x ↔ HeaderExit.Fiber code x := by
  constructor
  · rintro ⟨_,_,ok,_,returns,eq⟩
    have fit := HeaderExit.new_bound ok returns
    exact ⟨fit.1,fit.2,eq⟩
  · rintro ⟨lo,hi,eq⟩
    obtain ⟨ok,old,new⟩ := ready (a := 0) (b := x.toNat) (by decide) (by omega)
    rw [Int.toNat_of_nonneg lo] at new
    exact ⟨_,_,ok,old,new,eq⟩

theorem adaptive_iff {code : Nat} (ok : code < 256) (k : Nat) :
    (∃ tree : HeaderExit.Questions k, ∀ x, Attained code x → tree.read x = x) ↔
      23 ≤ k := by
  simp only [attained_iff]
  exact HeaderExit.adaptive_iff ok k

end AbiLean.HeaderScalar
