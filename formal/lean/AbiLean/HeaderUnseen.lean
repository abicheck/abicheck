/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.HeaderPrint
import AbiLean.HeaderContract

/-!
# No uniform finite suite of raw direct-read clients

All three headers supply the same local constant. They differ only in a
global declaration that no test names. Its value changes in one replacement
and it disappears in the other. The distinguishing client and all headers
are concrete byte lists in the admitted grammar.
-/
namespace AbiLean.HeaderUnseen
open HeaderLex HeaderText HeaderPrint HeaderRaw
open SourceProjection (Use Env read)
open CoverageTransfer (Compatible)
open HeaderContract (keep semantics)

/-- Unsupported input, refusal and a returned integer are distinct. -/
def sample (file client : Bytes) : Option (Option Int) := do
  let env ← elaborate file
  let use ← HeaderClient.parse client
  return read env use

private def roots (tests : List Bytes) :=
  tests.filterMap fun bs => (HeaderClient.parse bs).map Use.name

private def avoid (tests : List Bytes) := "#" :: "cfg" :: reserved ++ roots tests

private def fresh (tests : List Bytes) :=
  String.mk ('a' :: List.replicate ((avoid tests).map String.length).sum 'a')

private theorem absent (tests : List Bytes) : fresh tests ∉ avoid tests := by
  have bound : ∀ ns : List Nat, ∀ n ∈ ns, n ≤ ns.sum := by
    intro ns
    induction ns with
    | nil => simp
    | cons a ns ih =>
      intro n mem
      rw [List.sum_cons]
      rcases List.mem_cons.mp mem with rfl | tail
      · omega
      · exact Nat.le_trans (ih n tail) (Nat.le_add_left _ _)
  intro present
  have lt := bound _ _ (List.mem_map_of_mem String.length present)
  simp [fresh,String.length_mk] at lt
  omega

private theorem allowed (tests : List Bytes) : ordinary (fresh tests) = true := by
  apply Bool.and_eq_true_iff.mpr
  constructor
  · unfold named fresh
    apply Bool.and_eq_true_iff.mpr
    refine ⟨by decide +kernel,List.all_eq_true.mpr ?_⟩
    intro c mem
    obtain rfl := (List.mem_replicate.mp mem).2
    decide +kernel
  · have nr : fresh tests ∉ reserved :=
      fun m => absent tests (by simp [avoid,m])
    simpa [List.contains_iff_mem] using nr

private def line := "#define LOCAL const int cfg = 7;\n"

def control := bytes line

private def add (word : String) (bs : Bytes) := bytes word ++ 32 :: bs

private theorem add_lf {bs : Bytes} (word : String) (h : bs.getLast? = some 10) :
    (add word bs).getLast? = some 10 := by
  rw [add,List.getLast?_append,show 32 :: bs = [32] ++ bs from rfl,List.getLast?_append,h]
  rfl

def withGlobal (s : String) (high : Bool) :=
  add "static" (add "const" (add "int" (add s (bytes ((if high then "= 8;\n" else "= 7;\n") ++ line)))))

private def localEnv : Env := [("cfg",.integer 7)]

private def globals (s : String) (high : Bool) : Env :=
  [("cfg",.integer 7),(s,.integer (if high then 8 else 7))]

private def macroWords := ["#","define","LOCAL","const","int","cfg","=","7",";"]

private def decl (s : String) (high : Bool) :=
  ["static","const","int",s,"=",if high then "8" else "7",";"]

private theorem localDirective :
    HeaderParse.Directive macroWords (some ⟨.scalar,"cfg",.num 7⟩) :=
  .present (.decl (ty := .scalar) (name := "cfg") (rest := [])
    (.num (s := "7") (n := 7) (by decide +kernel)))

theorem control_file : File control localEnv := by
  refine ⟨_,_,header_iff.mp ?_,.only localDirective,?_,HeaderElab.elab_iff.mp ?_⟩
  · decide +kernel
  · decide +kernel
  · rfl

private theorem lex_global {s : String} (ok : ordinary s = true) (high : Bool) :
    Lexed (withGlobal s high) (decl s high ++ "\n" :: macroWords ++ ["\n"]) := by
  apply token (s := "static") (by decide +kernel)
  apply token (s := "const") (by decide +kernel)
  apply token (s := "int") (by decide +kernel)
  apply token (ordinary_printable ok)
  apply tokens_iff.mp
  cases high <;> decide +kernel

private theorem global_file {s : String} (ok : ordinary s = true) (ne : s ≠ "#") (high : Bool) :
    File (withGlobal s high) (globals s high) := by
  have headerTokens : HeaderTokens (withGlobal s high) (decl s high ++ macroWords) := by
    have lf : (withGlobal s high).getLast? = some 10 := by
      unfold withGlobal
      repeat apply add_lf
      cases high <;> decide +kernel
    refine ⟨lf,_,lex_global ok high,frame_iff.mp ?_⟩
    have nl : s ≠ "\n" := by
      rintro rfl
      exact absurd ok (by decide +kernel)
    cases high <;> simp [frame,decl,cut,beforeHash,beforeLF,ne,startsLine,eraseLines,nl,macroWords]
  let h : HeaderSyntax.Header := ⟨[],
    some ⟨.scalar,s,.num (if high then 8 else 7)⟩, some ⟨.scalar,"cfg",.num 7⟩⟩
  refine ⟨_,h,headerTokens,?_,?_,HeaderElab.elab_iff.mp ?_⟩
  · have num : HeaderSyntax.number (if high then "8" else "7") =
        some (if high then 8 else 7) := by cases high <;> decide +kernel
    exact .global (.decl (ty := .scalar) (name := s) (rest := macroWords) (.num num)) localDirective
  · simp [h,names,objOK,tyOK,ok,show ordinary "cfg" = true by decide +kernel]
  · cases high <;> rfl

private theorem sample_of {raw : Bytes} {env : Env} (file : File raw env) (c : Bytes) :
    sample raw c = (HeaderClient.parse c).map (read env) := by
  rw [sample,file_iff.mpr file]
  cases HeaderClient.parse c <;> rfl

private theorem compare {old new client : Bytes} {a b : Env} {u : Use}
    (left : File old a) (right : File new b) (prog : HeaderClient.Program client u)
    (value : read a u = some 7) :
    let x : Files := ⟨client,old,new⟩
    Domain x ∧ (Compatible semantics (keep .source) x ↔ read b u ≠ none) ∧
      (Compatible semantics (keep .rebuiltBehavior) x ↔ read b u = some 7) := by
  intro x
  have valid : CoverageSource.Domain ⟨a,b,[u]⟩ := by
    simp [CoverageSource.Domain,CoverageSource.Valid,value]
  have ready : Ready x u a b := ⟨prog,left,right⟩
  have ok : HeaderContract.graph x ⟨a,b,[u]⟩ :=
    project_iff.mpr ⟨⟨u,ready,rfl⟩,valid⟩
  refine ⟨⟨u,a,b,7,ready,returns_iff.mpr value⟩,?_,?_⟩
  · rw [HeaderContract.source_iff ok,Ne,SourceProjection.verdict,ApiBasis.rebuilt_rejects_iff]
    simp
  · rw [HeaderContract.rebuilt_iff ok,SourceProjection.verdict,ApiBasis.rebuilt_accepts_iff _ _ _ valid]
    simp [value]

/-- One old-valid client remains successful. A second old-valid client
separates both replacements and identifies the distinct contract failures. -/
structure Missed (tests : List Bytes) (old changed gone stable probe : Bytes) : Prop where
  same : ∀ c ∈ tests, sample old c = sample changed c ∧ sample old c = sample gone c
  shared : sample old stable = some (some 7) ∧ sample changed stable = some (some 7) ∧
    sample gone stable = some (some 7)
  unseen : probe ∉ tests
  differs : sample old probe = some (some 7) ∧ sample changed probe = some (some 8) ∧
    sample gone probe = some none
  behavior : Domain ⟨probe,old,changed⟩ ∧
    Compatible semantics (keep .source) ⟨probe,old,changed⟩ ∧
    ¬ Compatible semantics (keep .rebuiltBehavior) ⟨probe,old,changed⟩
  rejection : Domain ⟨probe,old,gone⟩ ∧
    ¬ Compatible semantics (keep .source) ⟨probe,old,gone⟩ ∧
    ¬ Compatible semantics (keep .rebuiltBehavior) ⟨probe,old,gone⟩

theorem no_uniform_suite (tests : List Bytes) :
    ∃ old changed gone stable probe, Missed tests old changed gone stable probe := by
  let name := fresh tests
  have no : name ≠ "#" ∧ name ≠ "cfg" ∧ name ∉ roots tests := by
    have h := absent tests
    simp [avoid] at h
    exact ⟨h.1,h.2.1,h.2.2.2⟩
  let target : Use := ⟨name,[]⟩
  let common : Use := ⟨"cfg",[]⟩
  have legal : HeaderClient.legal target = true := by
    simp [HeaderClient.legal,target,name,allowed]
  have ctrl : HeaderClient.legal common = true := by decide +kernel
  have old := global_file (allowed tests) no.1 false
  have new := global_file (allowed tests) no.1 true
  have distinct : "cfg" ≠ name := Ne.symm no.2.1
  have seven : read (globals name false) target = some 7 := by
    simp [SourceProjection.read,SourceProjection.lookup,SourceProjection.follow,globals,target,distinct]
  have eight : read (globals name true) target = some 8 := by
    simp [SourceProjection.read,SourceProjection.lookup,SourceProjection.follow,globals,target,distinct]
  have missing : read localEnv target = none := by
    simp [SourceProjection.read,SourceProjection.lookup,localEnv,target,distinct]
  refine ⟨withGlobal name false,withGlobal name true,control,render common,render target,?_⟩
  constructor
  · intro c mem
    rw [sample_of old,sample_of new,sample_of control_file]
    cases eq : HeaderClient.parse c with
    | none => exact ⟨rfl,rfl⟩
    | some u =>
      have ne : name ≠ u.name := by
        intro h
        exact no.2.2 (List.mem_filterMap.mpr ⟨c,mem,by simp [eq,h]⟩)
      have different : (fresh tests == u.name) = false := by
        simp [show fresh tests ≠ u.name from ne]
      simp [globals,localEnv,SourceProjection.read,SourceProjection.lookup,List.find?,different]
  · rw [sample_of old,sample_of new,sample_of control_file,roundtrip ctrl]
    exact ⟨rfl,rfl,rfl⟩
  · intro hit
    exact no.2.2 (List.mem_filterMap.mpr ⟨_,hit,by rw [roundtrip legal]; rfl⟩)
  · rw [sample_of old,sample_of new,sample_of control_file,roundtrip legal]
    exact ⟨congrArg some seven,congrArg some eight,congrArg some missing⟩
  · obtain ⟨dom,src,run⟩ := compare old new (program legal) seven
    exact ⟨dom,src.mpr (by rw [eight]; simp),fun ok =>
      (by decide : (some 8 : Option Int) ≠ some 7) (eight.symm.trans (run.mp ok))⟩
  · obtain ⟨dom,src,run⟩ := compare old control_file (program legal) seven
    exact ⟨dom,fun ok => src.mp ok missing,fun ok =>
      (by decide : (none : Option Int) ≠ some 7) (missing.symm.trans (run.mp ok))⟩

/-- A single finite list cannot certify either contract over all admitted
headers, even if it records every test's full result. -/
def Uniform (tests : List Bytes) (axis : CoverageContract.Axis) :=
  ∀ old new, (∀ c ∈ tests, sample old c = sample new c) →
    ∀ c, Domain ⟨c,old,new⟩ → Compatible semantics (keep axis) ⟨c,old,new⟩

theorem impossible (tests : List Bytes) :
    ¬ Uniform tests .source ∧ ¬ Uniform tests .rebuiltBehavior := by
  obtain ⟨old,changed,gone,_,probe,m⟩ := no_uniform_suite tests
  exact ⟨fun h => m.rejection.2.1 (h old gone (fun c hit => (m.same c hit).2) probe m.rejection.1),
    fun h => m.behavior.2.2 (h old changed (fun c hit => (m.same c hit).1) probe m.behavior.1)⟩

end AbiLean.HeaderUnseen
