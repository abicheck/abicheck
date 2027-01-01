/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverImages

/-!
# Discovery before version checks

The plan interleaves emitted text with raw strace records. An earlier
provider is opened directly. Both readers are found in the root. With
empty hwcaps directories, the shared name visits the ordered installation
directories until the first hit. Only a complete miss enters the cache and
system search. There is no retry after a version or symbol refusal.
-/
namespace AbiLean.DiscoverPlan
open DiscoverTape (Plan)
open DiscoverFormat
open DiscoverSearch (Attempt Recorded attempts)
open DiscoverImages (Maps Shape Images)
open OwnerPath (Search)
open OwnerPlacement (Bases)
open RelayFiles (File)
open AliasFiles (Host)

def reservation (exec : Bool) (size base : Nat) :=
  let r := DiscoverOverlay.reserve exec size base
  let prot := if r.prot == 5 then "PROT_READ|PROT_EXEC" else "PROT_READ"
  "mmap(NULL, " ++ toString r.length ++ ", " ++ prot ++
    ", MAP_PRIVATE|MAP_DENYWRITE, 3, 0) = " ++ addr r.start

def fixed (size base : Nat) :=
  let r := DiscoverOverlay.overlay size base
  "mmap(" ++ addr r.start ++ ", " ++ toString r.length ++
    ", PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_FIXED|MAP_DENYWRITE, 3, 0) = " ++ addr r.start

def load (c : Context) (file : String) (m : Shape) (exec : Bool) (base : Nat) : Plan :=
  say c ("file=" ++ file ++ " [0];  generating link map") ++
    [.inr (some (reservation exec m.size base)),.inr (some (fixed m.size base)),
      .inr (some closed)] ++ fields c m base

def earlier (c : Context) (s : Search) (b : Bases) : Option Shape → Plan
  | none => []
  | some m =>
      request c c.extra ((c.names s).path .app) ++ [.inr (some (opened c.extra true))] ++
        load c c.extra m false b.extra

def readers (c : Context) (s : Search) (b : Bases) (ms : Maps) : Plan :=
  let app := (c.names s).path .app
  let a := "libleft.so.1"
  let z := "libright.so.1"
  start c s a app true ++ (caps c.root).flatMap (fun d => attempt c d a false) ++
    attempt c c.root a true ++ say c "" ++ load c a ms.left true b.left ++
    start c s z app false ++ attempt c c.root z true ++ say c "" ++ load c z ms.right true b.right

def before (c : Context) (s : Search) (b : Bases) (ms : Maps) : Plan :=
  vdso c ++ earlier c s b ms.extra ++ readers c s b ms ++
    start c s shared ((c.names s).path .left) false ++ attempt c c.root shared false

def finish (c : Context) (b : Bases) : Option Shape → Plan
  | none => fallback c
  | some m => say c "" ++ load c shared m false b.owner

def render (c : Context) (s : Search) (b : Bases) (ms : Maps) (rows : List Attempt) :=
  before c s b ms ++ rows.flatMap (environment c) ++ finish c b ms.owner

def plan (c : Context) (h : Host) (s : Search) (pre : Option File) (b : Bases) : Option Plan :=
  if c.valid pre = true ∧ s.order = [0,1] then
    (DiscoverImages.inspect h s pre).map fun ms => render c s b ms (attempts s need)
  else none

def Discovery (c : Context) (h : Host) (s : Search) (pre : Option File) (b : Bases) (p : Plan) :=
  c.valid pre = true ∧ s.order = [0,1] ∧
    ∃ ms rows, Images h s pre ms ∧ Recorded s need rows ∧ render c s b ms rows = p

variable {c : Context} {h : Host} {s : Search} {pre : Option File} {b : Bases} {p : Plan}

theorem plan_iff :
    plan c h s pre b = some p ↔ Discovery c h s pre b p := by
  simp only [plan,Discovery,Option.ite_none_right_eq_some,Option.map_eq_some,
    ← DiscoverImages.inspect_iff,← DiscoverSearch.attempts_iff,and_assoc]
  cases DiscoverImages.inspect h s pre <;> simp

/-- An observed attempt at a base directory has an open at precisely
the byte following its trying-file line, even when another file was
already mapped or a later validation step will fail. -/
theorem tried {ms : Maps} {rows : List Attempt} {d : Nat} {f : Option File}
    {t : DiscoverTape.Trace} (mem : (d,f) ∈ rows)
    (matchLog : DiscoverTape.Matches t (render c s b ms rows)) :
    ∃ x y, t = x ++ .inr (some (opened (c.dir d ++ "/" ++ shared) f.isSome)) :: y := by
  obtain ⟨l,r,eq⟩ := List.append_of_mem mem
  let path := c.dir d ++ "/" ++ shared
  let a := before c s b ms ++ l.flatMap (environment c) ++
    (caps (c.dir d)).flatMap (fun dir => attempt c dir shared false) ++
    say c ("  trying file=" ++ path)
  let tail := r.flatMap (environment c) ++ finish c b ms.owner
  have split : render c s b ms rows =
      a ++ .inr (some (opened path f.isSome)) :: tail := by
    simp only [eq,render,List.flatMap_append,List.flatMap_cons,a,tail,List.append_assoc]
    simp [environment,attempt,path,List.append_assoc]
  rw [split] at matchLog
  obtain ⟨x,y,found,_⟩ := DiscoverTape.witness matchLog
  exact ⟨x,y,found⟩

end AbiLean.DiscoverPlan
