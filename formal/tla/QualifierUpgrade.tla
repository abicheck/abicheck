------------------------ MODULE QualifierUpgrade ------------------------
VARIABLES old, new, client, returns, callback, phase
vars == <<old,new,client,returns,callback,phase>>
Q == SUBSET {"const","volatile"}
Fits(api) == IF callback THEN api = client ELSE IF returns THEN api \subseteq client ELSE client \subseteq api
Init == /\ old \in Q /\ new \in Q /\ client \in Q /\ returns \in BOOLEAN
        /\ callback \in BOOLEAN /\ phase = "baseline"
Next == /\ UNCHANGED <<old,new,client,returns,callback>>
        /\ CASE phase = "baseline" ->
                  phase' = IF Fits(old) THEN "upgrade" ELSE "inapplicable"
             [] phase = "upgrade" ->
                  phase' = IF Fits(new) THEN "compatible" ELSE "regressed"
             [] OTHER -> phase' = phase
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Terminal == phase \in {"compatible","regressed","inapplicable"}
Missing(api) == IF callback THEN (api \ client) \cup (client \ api) ELSE IF returns THEN api \ client ELSE client \ api
Correct == Terminal =>
    /\ (phase = "inapplicable" <=> Missing(old) # {})
    /\ (phase = "regressed" <=> (Missing(old) = {} /\ Missing(new) # {}))
Terminates == <>Terminal
=========================================================================
