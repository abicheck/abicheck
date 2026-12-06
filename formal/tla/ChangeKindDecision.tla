------------------------------ MODULE ChangeKindDecision ------------------------------
(* The ChangeKind decision pipeline, end to end, as one abstract state machine:

     observed findings (each with a ChangeKind and that kind's default verdict)
       -> relation-based dedup / subsumption   (compare/finding_dedup.py,
          model/change_catalog/subsumption.py; edges = <<dropped, survivor>>)
       -> policy disposition: suppress / reclassify / acknowledge
          (policy/finding_disposition/, ADR-067)
       -> verdict aggregation (max over the gating findings)
       -> exit code (policy/severity.py legacy_exit_code)

   Verdict ranks: 0 NO_CHANGE, 1 COMPATIBLE, 2 COMPATIBLE_WITH_RISK,
   3 API_BREAK, 4 BREAKING. Kinds are the catalog's kind values (strings);
   VerdictOf and DropEdges are instantiated from the real catalog by
   MC_ChangeKindDecision.tla (the Python test pins them to the registry).

   Modelling choices (assumptions, not verified properties of the code):
   - dedup runs before policy, and only between findings still visible;
   - an acknowledged finding stays visible, recorded and gating; only an
     accepted one (`breaks: accept`, API_BREAK or BREAKING) leaves the gate
     (policy decides acceptance, not facts: ADR-066/067);
   - a suppressed finding leaves the visible list and the gate.

   Two-sided extension (evidence tiers and "same fact"):
   - TierOf[k] is the evidence tier that produces kind k: 0 binary, 1 header,
     2 source replay (L4/L5). A run with more evidence observes more tiers.
   - Twins is the "same fact" relation between kinds (symmetric, transitively
     closed): the replay restatement of a header finding
     (compare/source_replay_twins.REPLAY_TWINS), an ELF-only finding and its
     header-tier partner, a dedup-category pair, registry variant_of /
     same_event_as / subsumed_by. A fold along a Twins pair drops one copy of
     ONE fact; a fold along a DropEdges pair outside Twins drops a consequence.
   - ReplayKinds are the replay kinds of REPLAY_TWINS; each heads one row.
   - ReplayPairs are the REPLAY_TWINS pairs (a RESTATEMENTS pair stays one,
     though it leaves Twins), which the runtime
     pairs one for one (source_replay_twins._pair_one_twin). Other Twins folds,
     such as an ELF-only removal into its visibility partner, absorb every copy.
   TwinVerdictEqual: a same-fact fold keeps a survivor whose verdict equals the
   dropped copy's (no escalation, no lowering through the fold).
   EvidenceMonotone: the verdict a fact contributes is the one its lowest
   observing tier gives; seeing it again at a higher tier never changes it.

   Mutant selects a seeded defect so the checkers can be shown to catch it:
   "none", "unrecorded_dedup", "silent_suppress", "policy_rewrites_fact",
   "exit_from_facts". A weaker-survivor catalog edge is seeded through
   DropEdges instead (ChangeKindDecision_weak.cfg); an escalating and a
   lowering twin through VerdictOf/DropEdges (ChangeKindDecision_escalate.cfg,
   ChangeKindDecision_lower.cfg).

   Independent transcription: formal/tla/check_changekind_decision.py. *)
EXTENDS Naturals, FiniteSets

CONSTANTS Findings, Kinds, VerdictOf, DropEdges, ExitOf, Mutant, None,
          TierOf, Twins, ReplayPairs, ReplayKinds

Ranks == 0..4
Max(S) == IF S = {} THEN 0 ELSE CHOOSE m \in S : \A x \in S : x <= m
Min(S) == CHOOSE m \in S : \A x \in S : m <= x

VARIABLES phase, kindOf, facts, gone, survivor, disp, eff, exit, mode

vars == <<phase, kindOf, facts, gone, survivor, disp, eff, exit, mode>>

(* The acknowledgment policy, fixed for a run: "default" keeps every
   acknowledged finding gating; "accept" is `breaks: accept`. *)
Modes == {"default", "accept"}
(* `breaks: accept` lifts only an acknowledged break (API_BREAK, BREAKING). *)
AcceptableRanks == {3, 4}

Init ==
  /\ phase = "dedup"
  /\ kindOf \in [Findings -> Kinds]
  /\ facts = [f \in Findings |-> VerdictOf[kindOf[f]]]
  /\ eff = [f \in Findings |-> VerdictOf[kindOf[f]]]
  /\ gone = {}
  /\ survivor = [f \in Findings |-> None]
  /\ disp = [f \in Findings |-> "none"]
  /\ exit = 0
  /\ mode \in Modes

(* f is folded into g: f leaves the visible list, g survives. *)
Dedup(f, g) ==
  /\ phase = "dedup"
  /\ f # g /\ f \notin gone /\ g \notin gone
  /\ <<kindOf[f], kindOf[g]>> \in DropEdges
  (* A replay twin pairs one for one: a header copy absorbs one replay copy.
     Every other fold (ELF-only into visibility) absorbs every copy. *)
  (* Each REPLAY_TWINS row pairs its copies one for one, and every row runs
     on its own: two folds into g conflict only when they come from the same
     row, i.e. the dropped copies share a kind or g is the row's replay kind. *)
  /\ <<kindOf[f], kindOf[g]>> \in ReplayPairs =>
       \A h \in gone : ~(/\ survivor[h] = g
                         /\ <<kindOf[h], kindOf[g]>> \in ReplayPairs
                         /\ (kindOf[h] = kindOf[f] \/ kindOf[g] \in ReplayKinds))
  /\ gone' = gone \cup {f}
  /\ survivor' = IF Mutant = "unrecorded_dedup" THEN survivor
                 ELSE [survivor EXCEPT ![f] = g]
  /\ UNCHANGED <<phase, kindOf, facts, disp, eff, exit, mode>>

EndDedup ==
  /\ phase = "dedup" /\ phase' = "policy"
  /\ UNCHANGED <<kindOf, facts, gone, survivor, disp, eff, exit, mode>>

Suppress(f) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] = "none"
  /\ gone' = gone \cup {f}
  /\ disp' = IF Mutant = "silent_suppress" THEN disp
             ELSE [disp EXCEPT ![f] = "suppressed"]
  /\ UNCHANGED <<phase, kindOf, facts, survivor, eff, exit, mode>>

Reclassify(f, r) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] = "none"
  /\ r \in 1..4 /\ r # facts[f]  (* a ReclassifyRule never targets NO_CHANGE *)
  /\ disp' = [disp EXCEPT ![f] = "reclassified"]
  /\ eff' = [eff EXCEPT ![f] = r]
  /\ facts' = IF Mutant = "policy_rewrites_fact" THEN [facts EXCEPT ![f] = r]
              ELSE facts
  /\ UNCHANGED <<phase, kindOf, gone, survivor, exit, mode>>

(* Acknowledgments apply after reclassification (resolve_reclassifications
   leaves the record GATING; resolve_acknowledgments then reads its effective
   verdict), so a reclassified finding can still be acknowledged or accepted.
   An acknowledgment records intent and keeps gating. Under the explicit
   acceptance mode (breaks: accept), acknowledging an acceptable break IS
   accepting it (policy/disposition_acknowledgment), so that case is Accept. *)
Acknowledge(f) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] \in {"none", "reclassified"}
  /\ ~(mode = "accept" /\ eff[f] \in AcceptableRanks)
  /\ disp' = [disp EXCEPT ![f] = "acknowledged"]
  /\ UNCHANGED <<phase, kindOf, facts, gone, survivor, eff, exit, mode>>

Accept(f) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] \in {"none", "reclassified"}
  /\ mode = "accept" /\ eff[f] \in AcceptableRanks
  /\ disp' = [disp EXCEPT ![f] = "accepted"]
  /\ UNCHANGED <<phase, kindOf, facts, gone, survivor, eff, exit, mode>>

Gating == {f \in Findings \ gone : disp[f] # "accepted"}
GateVerdict == Max({eff[f] : f \in Gating})

Finish ==
  /\ phase = "policy" /\ phase' = "done"
  /\ exit' = ExitOf[IF Mutant = "exit_from_facts"
                    THEN Max({facts[f] : f \in Gating})
                    ELSE GateVerdict]
  /\ UNCHANGED <<kindOf, facts, gone, survivor, disp, eff, mode>>

Next ==
  \/ \E f, g \in Findings : Dedup(f, g)
  \/ EndDedup
  \/ \E f \in Findings : Suppress(f)
  \/ \E f \in Findings, r \in Ranks : Reclassify(f, r)
  \/ \E f \in Findings : Acknowledge(f)
  \/ \E f \in Findings : Accept(f)
  \/ Finish
  \/ (phase = "done" /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars

(* ---- invariants ---- *)

(* Every observed finding is visible, folded into a recorded survivor whose
   kind it pairs with, or disposed with a recorded rule. *)
NoSilentLoss ==
  \A f \in gone :
    \/ disp[f] = "suppressed"
    \/ /\ survivor[f] # None
       /\ <<kindOf[f], kindOf[survivor[f]]>> \in DropEdges

(* Dedup never lowers the technical (pre-policy) aggregate verdict. *)
Deduped == {f \in gone : disp[f] # "suppressed"}
SeverityPreserved ==
  Max({VerdictOf[kindOf[f]] : f \in Findings \ Deduped})
    = Max({VerdictOf[kindOf[f]] : f \in Findings})

(* A same-fact fold neither escalates nor lowers the fact's verdict. *)
TwinVerdictEqual ==
  \A f \in Deduped :
    (survivor[f] # None /\ <<kindOf[f], kindOf[survivor[f]]>> \in Twins)
      => VerdictOf[kindOf[f]] = VerdictOf[kindOf[survivor[f]]]

(* The fact a kind observes, as the set of kinds that restate it. *)
FactOf(k) == {k} \cup {j \in Kinds : <<k, j>> \in Twins}

(* Every fact still visible contributes the verdict its lowest observing tier
   gives: more evidence may add facts, never re-rate one already observed. *)
EvidenceMonotone ==
  \A f \in Findings \ Deduped :
    LET obs  == {g \in Findings : kindOf[g] \in FactOf(kindOf[f])}
        low  == Min({TierOf[kindOf[g]] : g \in obs})
        base == Max({VerdictOf[kindOf[g]] : g \in {h \in obs : TierOf[kindOf[h]] = low}})
        seen == Max({VerdictOf[kindOf[g]] : g \in obs \ Deduped})
    IN seen = base

(* Policy changes acceptance, never the observed facts. *)
PolicyDoesNotChangeFacts == \A f \in Findings : facts[f] = VerdictOf[kindOf[f]]

ExitMonotone == \A a, b \in Ranks : a <= b => ExitOf[a] <= ExitOf[b]

ExitMatchesVerdict == phase = "done" => exit = ExitOf[GateVerdict]
=============================================================================
