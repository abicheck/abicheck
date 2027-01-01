/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverTape
import AbiLean.DiscoverSearch
import AbiLean.DiscoverMap
import AbiLean.SealNames

/-!
# Diagnostic and file-call language for one glibc and strace profile

Arguments are original spellings. The archive can move without changing any
of them. There is no filesystem access here. File descriptors start at 3,
each new image uses that descriptor and closes it before the next search.
-/
namespace AbiLean.DiscoverFormat
open DiscoverTape (Plan)
open DiscoverSearch (Attempt attempts winner)
open SealNames (bytes)
open SealText (Names)
open OwnerPath (Search)
open RelayFiles (File)

structure Context where
  root : String
  scenario : String
  reverse : Bool
  earlier : String
  pid : Nat

def atom (s : String) : Bool :=
  !s.isEmpty && s.toList.all (fun c => c.isAlphanum || c == '_' || c == '-')

def Context.valid (c : Context) (pre : Option File) : Bool :=
  c.root.startsWith "/" && ((c.root.drop 1).splitOn "/").all atom && atom c.scenario &&
    (if pre.isSome then atom c.earlier && c.earlier != "-" else c.earlier == "-") &&
    decide (0 < c.pid ∧ c.pid < 10^10)

def pad (c : Char) (width : Nat) (s : String) :=
  String.mk (List.replicate (width - s.length) c) ++ s

def addr (a : Nat) (width : Nat := 0) :=
  "0x" ++ pad '0' width (String.mk (Nat.toDigits 16 a)).toLower

def Context.stamp (c : Context) := pad ' ' 10 (toString c.pid) ++ ":\t"

def Context.dir (c : Context) (d : Nat) :=
  c.root ++ "/" ++ c.scenario ++
    if (d == 0) != c.reverse then "/early" else "/late"

def Context.extra (c : Context) :=
  if c.earlier == "-" then "-" else c.root ++ "/preload/" ++ c.earlier ++ "/libbefore.so.1"

def shared := "libshared.so.1"
def need := bytes shared

def Context.names (c : Context) (s : Search) : Names :=
  ⟨c.stamp,fun
    | .app => c.root ++ "/client"
    | .left => c.root ++ "/libleft.so.1"
    | .right => c.root ++ "/libright.so.1"
    | .extra => c.extra
    | .owner => match winner s need with
      | none => "-"
      | some d => c.dir d ++ "/" ++ shared⟩

def say (c : Context) (s : String) : Plan := [.inl (bytes (c.stamp ++ s ++ "\n"))]

def vdso (c : Context) : Plan :=
  ["clock_gettime","gettimeofday","time","getcpu","clock_getres","getrandom"].flatMap fun symbol =>
    say c ("binding file linux-vdso.so.1 [0] to linux-vdso.so.1 [0]: normal symbol `__vdso_" ++
      symbol ++ "' [LINUX_2.6]")

def request (c : Context) (file caller : String) : Plan :=
  say c "" ++ say c ("file=" ++ file ++ " [0];  needed by " ++ caller ++ " [0]")

def search (c : Context) (dirs : List String) (source : String) :=
  say c (" search path=" ++ String.intercalate ":" dirs ++ "\t\t(" ++ source ++ ")")

def opened (path : String) (hit : Bool) :=
  "openat(AT_FDCWD, \"" ++ path ++ "\", O_RDONLY|O_CLOEXEC) = " ++
    (if hit then "3" else "-1 ENOENT (No such file or directory)")

def closed := "close(3)" ++ String.mk (List.replicate 32 ' ') ++ "= 0"

def attempt (c : Context) (dir file : String) (hit : Bool) : Plan :=
  let path := dir ++ "/" ++ file
  say c ("  trying file=" ++ path) ++ [.inr (some (opened path hit))]

def caps (d : String) :=
  ["4","3","2"].map (fun n => d ++ "/glibc-hwcaps/x86-64-v" ++ n)

def expand (d : String) := caps d ++ [d]

def start (c : Context) (s : Search) (file caller : String) (initial : Bool) : Plan :=
  let root := if initial then expand c.root else [c.root]
  request c file caller ++ say c ("find library=" ++ file ++ " [0]; searching") ++
    search c (root ++ s.order.flatMap (fun d => expand (c.dir d))) "LD_LIBRARY_PATH"

def environment (c : Context) (a : Attempt) : Plan :=
  let d := c.dir a.1
  (caps d).flatMap (fun p => attempt c p shared false) ++ attempt c d shared a.2.isSome

def directories := ["/lib/x86_64-linux-gnu","/usr/lib/x86_64-linux-gnu","/lib","/usr/lib"]

def fallback (c : Context) : Plan :=
  let dirs := directories.flatMap expand
  say c " search cache=/etc/ld.so.cache" ++
    [.inr (some (opened "/etc/ld.so.cache" true)),.inr none,.inr (some closed)] ++
    search c dirs "system search path" ++
    dirs.flatMap (fun d => attempt c d shared false) ++ say c ""

def fields (c : Context) (l : DiscoverMap.Layout) (base : Nat) : Plan :=
  say c ("  dynamic: " ++ addr (base+l.dynamic) 16 ++ "  base: " ++ addr base 16 ++
    "   size: " ++ addr l.size 16) ++
  say c ("    entry: " ++ addr (base+l.entry) 16 ++ "  phdr: " ++ addr (base+l.phdr) 16 ++
    "  phnum: " ++ pad ' ' 18 (toString l.phnum)) ++ say c ""

theorem path_chosen {s : Search} {c : Context} {d : Nat} {f : File}
    (last : (attempts s need).getLast? = some (d,some f)) :
    OwnerPath.Chosen s need (some f) ∧ (c.names s).path .owner = c.dir d ++ "/" ++ shared := by
  obtain ⟨win,hit⟩ := DiscoverSearch.last_iff.mp last
  exact ⟨hit,by simp [Context.names,win]⟩

theorem path_missing {s : Search} (c : Context) (miss : OwnerPath.Chosen s need none) :
    (c.names s).path .owner = "-" := by
  simp [Context.names,DiscoverSearch.winner_none.mpr miss]

end AbiLean.DiscoverFormat
