------------------------ MODULE QualifierUpgrade ------------------------
VARIABLES old, new, client, returns, family, phase
vars == <<old,new,client,returns,family,phase>>
Q == IF family = "nested" THEN SUBSET {"inner","leaf"} ELSE SUBSET {"const","volatile"}
LeafMatches(api) == ("leaf" \in api) = ("leaf" \in client)
Fits(api) == IF family = "callback" THEN api = client ELSE
             (family # "nested" \/ LeafMatches(api)) /\ IF returns THEN api \subseteq client ELSE client \subseteq api
Init == /\ family \in {"qual","callback","nested"}
        /\ old \in Q /\ new \in Q /\ client \in Q /\ returns \in BOOLEAN
        /\ phase = "baseline"
Next == /\ UNCHANGED <<old,new,client,returns,family>>
        /\ CASE phase = "baseline" ->
                  phase' = IF Fits(old) THEN "upgrade" ELSE "inapplicable"
             [] phase = "upgrade" ->
                  phase' = IF Fits(new) THEN "compatible" ELSE "regressed"
             [] OTHER -> phase' = phase
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Terminal == phase \in {"compatible","regressed","inapplicable"}
Missing(api) == IF family = "nested" /\ ~LeafMatches(api) THEN {"leaf"}
                ELSE IF family = "callback" THEN (api \ client) \cup (client \ api) ELSE IF returns THEN api \ client ELSE client \ api
Correct == Terminal =>
    /\ (phase = "inapplicable" <=> Missing(old) # {})
    /\ (phase = "regressed" <=> (Missing(old) = {} /\ Missing(new) # {}))
Terminates == <>Terminal
=========================================================================
