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
   - an acknowledged finding stays visible and recorded but leaves the gate
     (acknowledgment decides acceptance, not facts: ADR-066/067);
   - a suppressed finding leaves the visible list and the gate.

   Mutant selects a seeded defect so the checkers can be shown to catch it:
   "none", "unrecorded_dedup", "silent_suppress", "policy_rewrites_fact",
   "exit_from_facts". A weaker-survivor catalog edge is seeded through
   DropEdges instead (ChangeKindDecision_weak.cfg).

   Independent transcription: formal/tla/check_changekind_decision.py. *)
EXTENDS Naturals, FiniteSets

CONSTANTS Findings, Kinds, VerdictOf, DropEdges, ExitOf, Mutant, None

Ranks == 0..4
Max(S) == IF S = {} THEN 0 ELSE CHOOSE m \in S : \A x \in S : x <= m

VARIABLES phase, kindOf, facts, gone, survivor, disp, eff, exit

vars == <<phase, kindOf, facts, gone, survivor, disp, eff, exit>>

Init ==
  /\ phase = "dedup"
  /\ kindOf \in [Findings -> Kinds]
  /\ facts = [f \in Findings |-> VerdictOf[kindOf[f]]]
  /\ eff = [f \in Findings |-> VerdictOf[kindOf[f]]]
  /\ gone = {}
  /\ survivor = [f \in Findings |-> None]
  /\ disp = [f \in Findings |-> "none"]
  /\ exit = 0

(* f is folded into g: f leaves the visible list, g survives. *)
Dedup(f, g) ==
  /\ phase = "dedup"
  /\ f # g /\ f \notin gone /\ g \notin gone
  /\ <<kindOf[f], kindOf[g]>> \in DropEdges
  /\ gone' = gone \cup {f}
  /\ survivor' = IF Mutant = "unrecorded_dedup" THEN survivor
                 ELSE [survivor EXCEPT ![f] = g]
  /\ UNCHANGED <<phase, kindOf, facts, disp, eff, exit>>

EndDedup ==
  /\ phase = "dedup" /\ phase' = "policy"
  /\ UNCHANGED <<kindOf, facts, gone, survivor, disp, eff, exit>>

Suppress(f) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] = "none"
  /\ gone' = gone \cup {f}
  /\ disp' = IF Mutant = "silent_suppress" THEN disp
             ELSE [disp EXCEPT ![f] = "suppressed"]
  /\ UNCHANGED <<phase, kindOf, facts, survivor, eff, exit>>

Reclassify(f, r) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] = "none"
  /\ r \in Ranks /\ r # facts[f]
  /\ disp' = [disp EXCEPT ![f] = "reclassified"]
  /\ eff' = [eff EXCEPT ![f] = r]
  /\ facts' = IF Mutant = "policy_rewrites_fact" THEN [facts EXCEPT ![f] = r]
              ELSE facts
  /\ UNCHANGED <<phase, kindOf, gone, survivor, exit>>

Acknowledge(f) ==
  /\ phase = "policy" /\ f \notin gone /\ disp[f] = "none"
  /\ disp' = [disp EXCEPT ![f] = "acknowledged"]
  /\ UNCHANGED <<phase, kindOf, facts, gone, survivor, eff, exit>>

Gating == {f \in Findings \ gone : disp[f] # "acknowledged"}
GateVerdict == Max({eff[f] : f \in Gating})

Finish ==
  /\ phase = "policy" /\ phase' = "done"
  /\ exit' = ExitOf[IF Mutant = "exit_from_facts"
                    THEN Max({facts[f] : f \in Gating})
                    ELSE GateVerdict]
  /\ UNCHANGED <<kindOf, facts, gone, survivor, disp, eff>>

Next ==
  \/ \E f, g \in Findings : Dedup(f, g)
  \/ EndDedup
  \/ \E f \in Findings : Suppress(f)
  \/ \E f \in Findings, r \in Ranks : Reclassify(f, r)
  \/ \E f \in Findings : Acknowledge(f)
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

(* Policy changes acceptance, never the observed facts. *)
PolicyDoesNotChangeFacts == \A f \in Findings : facts[f] = VerdictOf[kindOf[f]]

ExitMonotone == \A a, b \in Ranks : a <= b => ExitOf[a] <= ExitOf[b]

ExitMatchesVerdict == phase = "done" => exit = ExitOf[GateVerdict]
=============================================================================
