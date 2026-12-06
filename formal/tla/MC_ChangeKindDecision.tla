--------------------------- MODULE MC_ChangeKindDecision ---------------------------
(* Constants for ChangeKindDecision taken from the real catalog: seven kinds and
   the dedup/subsumption edges between them (dropped, survivor):
     struct_size_changed  -> type_size_changed  (registry subsumed_by)
     func_became_inline   -> func_deleted        (finding_dedup deletion fold)
     var_value_changed    -> constant_changed    (finding_dedup constant fold)
     constexpr_value_changed -> constant_changed (REPLAY_TWINS, header owner)
   tests/test_changekind_decision_model.py pins these values to the registry.
   MCWeakEdges seeds a weaker-survivor edge (constant_changed folded into
   var_value_changed) that SeverityPreserved must reject.
   Two-sided part: constexpr_value_changed (tier 2, L4 replay) restates
   constant_changed (tier 1, header), equal verdict API_BREAK, so the pair is
   in MCTwins. MCEscVerdictOf rates the replay copy BREAKING (an escalating
   twin: the run's verdict now depends on whether the replay ran); with
   MCEscEdges the stronger copy survives (EvidenceMonotone must reject it),
   with MCLowEdges the weaker header copy survives (TwinVerdictEqual must). *)
EXTENDS ChangeKindDecision

MCKinds == {"struct_size_changed", "type_size_changed", "func_became_inline",
            "func_deleted", "var_value_changed", "constant_changed",
            "constexpr_value_changed"}

MCVerdictOf == [k \in MCKinds |->
  CASE k = "var_value_changed"  -> 1
    [] k = "func_became_inline" -> 2
    [] k = "constant_changed"   -> 3
    [] k = "constexpr_value_changed" -> 3
    [] OTHER                    -> 4]

MCEdges == {<<"struct_size_changed", "type_size_changed">>,
            <<"func_became_inline", "func_deleted">>,
            <<"var_value_changed", "constant_changed">>,
            <<"constexpr_value_changed", "constant_changed">>}

MCWeakEdges == MCEdges \cup {<<"constant_changed", "var_value_changed">>}

MCTierOf == [k \in MCKinds |-> CASE k = "constexpr_value_changed" -> 2 [] OTHER -> 1]

MCTwins == {<<"constexpr_value_changed", "constant_changed">>,
            <<"constant_changed", "constexpr_value_changed">>}

MCReplayKinds == {"constexpr_value_changed"}

MCEscVerdictOf == [MCVerdictOf EXCEPT !["constexpr_value_changed"] = 4]
MCEscEdges == (MCEdges \ {<<"constexpr_value_changed", "constant_changed">>})
                \cup {<<"constant_changed", "constexpr_value_changed">>}
MCLowEdges == MCEdges

MCExitOf == [r \in 0..4 |-> CASE r = 4 -> 4 [] r = 3 -> 2 [] OTHER -> 0]
=============================================================================
