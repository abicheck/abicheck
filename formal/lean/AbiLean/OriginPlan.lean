/- SPDX-License-Identifier: Apache-2.0 -/
import AbiLean.DiscoverMemory
import AbiLean.DiscoverPlan

/-!
# Ordered file operations of a successful search

Project the existing diagnostic tape to the operations using descriptor 3.
Each DSO contributes one successful open, two mappings and one close.
Earlier failed opens remain part of the complete trace check. The
projection only applies after that check and does not parse arbitrary
strace output.
-/
namespace AbiLean.OriginPlan
open AliasFiles (Host)
open RelayFiles (File)
open LiveSpace (Site hi base)
open OwnerPath (Search select)
open OwnerPlacement (Bases)
open DiscoverTape (Plan Effect effects)
open DiscoverSearch (attempts misses)
open DiscoverImages (Images Maps Shape)
open DiscoverMemory (file exec)
open DiscoverFormat
open DiscoverPlan

/-- In this tape language only openat starts with 'o'. A successful
open ends with '3', a failed open ends with ')'. Keep all other calls.
A cache marker is retained, but cannot arise on a successful search. -/
def keep : Effect → Bool
  | none => true
  | some line => line.data.head? != some 'o' || line.data.getLast? == some '3'

def sites (s : Search) (pre : Option File) : List Site :=
  (if pre.isSome then [.extra] else []) ++ [.left,.right] ++
    (if (select s need).isSome then [.owner] else [])

def block (c : Context) (s : Search) (b : Bases) (r : Site) : List Effect :=
  [some (opened ((c.names s).path r) true),
   some (reservation (exec r) (hi r) (base b r)),
   some (fixed (hi r) (base b r)),some closed]

variable {s : Search} {pre : Option File} {r : Site} {h : Host} {ms : Maps} {f : File}

theorem mem_iff (h : Host) :
    r ∈ sites s pre ↔ ∃ f, file h s pre r = some f := by
  cases pre <;> cases hit : select s need <;> cases r <;> simp [sites,hit,file]

theorem sites_nodup (s : Search) (pre : Option File) : (sites s pre).Nodup := by
  unfold sites
  cases pre.isSome <;> cases (select s need).isSome <;> decide

theorem keep_opened (path : String) (yes : Bool) :
    keep (some (opened path yes)) = yes := by
  cases yes <;> simp only [keep,opened,String.data_append,List.head?_append,
    List.getLast?_append] <;> rfl

theorem keep_reservation (mode : Bool) (size bias : Nat) :
    keep (some (reservation mode size bias)) = true := by
  simp only [keep,reservation,String.data_append,List.head?_append]
  rfl

theorem keep_fixed (size bias : Nat) : keep (some (fixed size bias)) = true := by
  simp only [keep,fixed,String.data_append,List.head?_append]
  rfl

theorem keep_closed : keep (some closed) = true := by decide

private def project (t : Plan) := (effects t).filter keep

private theorem append (a b : Plan) :
    project (a ++ b) = project a ++ project b := by
  simp only [project,effects,List.filterMap_append,List.filter_append]

private theorem quiet (c : Context) (a : String) : project (say c a) = [] := rfl

private theorem opened_op (path : String) :
    project [.inr (some (opened path true))] = [some (opened path true)] := by
  simp [project,effects,Sum.getRight?,keep_opened]

private theorem open_ok (c : Context) (dir name : String) :
    project (attempt c dir name true) = [some (opened (dir ++ "/" ++ name) true)] := by
  rw [attempt,append,quiet,opened_op,List.nil_append]

private theorem open_miss (c : Context) (dir name : String) :
    project (attempt c dir name false) = [] := by
  simp [attempt,project,effects,say,Sum.getRight?,keep_opened]

private theorem ignored (c : Context) (ds : List String) (name : String) :
    project (ds.flatMap (fun dir => attempt c dir name false)) = [] := by
  induction ds with
  | nil => rfl
  | cons d ds ih => rw [List.flatMap_cons,append,open_miss,ih,List.nil_append]

private theorem skipped (c : Context) (ds : List Nat) :
    project ((misses ds).flatMap (environment c)) = [] := by
  induction ds with
  | nil => rfl
  | cons d ds ih =>
    rw [show misses (d :: ds) = (d,none) :: misses ds from rfl,
      List.flatMap_cons,append,ih,List.append_nil]
    simp only [environment,append,ignored,Option.isSome_none,open_miss,List.nil_append]

private theorem loaded (c : Context) (name : String) (m : Shape) (mode : Bool) (bias : Nat) :
    project (load c name m mode bias) =
      [some (reservation mode m.size bias),some (fixed m.size bias),some closed] := by
  simp only [load,fields,append,quiet,List.nil_append,List.append_nil]
  simp [project,effects,Sum.getRight?,keep_reservation,keep_fixed,keep_closed]

private theorem preload (c : Context) (s : Search) (b : Bases) {m : Option Shape}
    (ok : DiscoverImages.Optional pre m) :
    project (earlier c s b m) =
      (if pre.isSome then [Site.extra] else []).flatMap (block c s b) := by
  cases pre <;> cases m
  · rfl
  · contradiction
  · contradiction
  · have size := ok.2.1
    simp only [earlier,request,append,quiet,opened_op,loaded,size,List.nil_append]
    rfl

private theorem front (c : Context) (s : Search) (b : Bases)
    (lt : ms.left.size = 8192) (rt : ms.right.size = 8192) :
    project (readers c s b ms) = [Site.left,.right].flatMap (block c s b) := by
  simp only [readers,start,request,search,append,quiet,ignored,open_ok,
    loaded,lt,rt,List.nil_append,List.append_nil,String.append_assoc]
  rfl

private theorem winner (c : Context) (b : Bases) {m : Option Shape}
    (ok : DiscoverImages.Optional (select s need) m) (hit : select s need = some f) :
    project ((attempts s need).flatMap (environment c) ++ finish c b m) =
      block c s b .owner := by
  rw [hit] at ok
  cases m with
  | none => contradiction
  | some m =>
    obtain ⟨prior,d,after,order,early,found⟩ := OwnerPath.select_iff.mp hit
    have tried := DiscoverSearch.found order early found
    have last := path_chosen (c := c) (s := s) (d := d) (f := f)
      (by rw [tried,List.getLast?_concat])
    simp only [tried,List.flatMap_append,List.flatMap_cons,List.flatMap_nil,
      List.append_nil,append,skipped,List.nil_append]
    simp only [environment,append,ignored,Option.isSome_some,open_ok,
      finish,quiet,loaded,ok.2.1,List.nil_append,block,last.2]
    rfl

/-- For any ordered directory list with a hit, the raw file operations
that use a descriptor are exactly the blocks, in occurrence order. -/
theorem effects_eq (c : Context) (b : Bases)
    (images : Images h s pre ms) (hit : select s need = some f) :
    (effects (render c s b ms (attempts s need))).filter keep =
      (sites s pre).flatMap (block c s b) := by
  obtain ⟨lt,rt,⟨_,chosen,owner⟩,extra⟩ := images
  rw [← OwnerPath.select_iff.mpr chosen] at owner
  have silent : project (vdso c) = [] := rfl
  change project _ = _
  rw [render,List.append_assoc,append,winner c b owner hit]
  rw [before,append,append,append,append,silent,preload _ _ _ extra,
    front _ _ _ lt.2.1 rt.2.1,open_miss]
  simp only [start,request,search,append,quiet,List.nil_append,List.append_nil,
    sites,hit,Option.isSome_some,if_true,List.flatMap_append]
  rfl

theorem matched {t : DiscoverTape.Trace} {c : Context} {b : Bases}
    (images : Images h s pre ms) (hit : select s need = some f)
    (matchLog : DiscoverTape.Matches t (render c s b ms (attempts s need))) :
    (effects t).filter keep = (sites s pre).flatMap (block c s b) := by
  rw [matchLog.all,effects_eq c b images hit]

end AbiLean.OriginPlan
