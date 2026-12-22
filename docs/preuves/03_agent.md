# Phase 3 — Orchestration agentique : preuves

Phase officielle 3 (= phase 7 du depot). Cette page couvre l'application des
budgets du §9. La qualification de bout en bout du graphe (trois sorties,
arret sur budget, reprise apres interruption) attend l'index reel de la
phase 2 : la lancer sur un index `--fake` produirait un graphe qui fonctionne
et des reponses qu'on ne peut pas montrer.

## 1. Ce que le sujet exige

> §9 — au plus 3 appels MCP, au plus 6 appels modele, au plus 60 secondes de
> traitement automatique, hors attente humaine.

Le code annoncait ces budgets et en appliquait deux sur trois. Les deux trous
trouves ne sont pas des oublis d'ecriture : ils viennent d'une erreur de
placement. Les budgets etaient verifies dans les noeuds du graphe, alors que
le cout est engage dans la couche de generation, que le compteur n'atteint pas.

## 2. Trou n°1 — l'horloge lue a l'entree, ignoree a la sortie

`budget.check_time()` se trouvait en `agent/graph.py:82` et `:134`, dans les
deux cas **avant** l'appel couteux. Dans `compose` la sequence etait :

```
check_time()  ->  answerer.answer(bundle)  ->  return
```

Rien ne verifiait apres. Or la generation est **la** depense : nous avons
mesure **162,9 s** pour un appel au 7B en phase 0. Une execution pouvait donc
passer le test des 60 s a t = 5 s, passer 163 s dans le modele, et declarer
`answered` a t = 168 s.

La limite n'etait pas depassee en silence par accident : elle etait posee a
l'entree et jamais relue. **Un appel qui commence dans le budget et se termine
hors du budget a depasse le budget**, et c'est la seule question que le code
d'origine ne posait pas.

Deuxieme couche : `generation/client.py:171` reglait le timeout du transport a
`max_processing_seconds * 4`, soit **240 s**. Le client etait configure pour
tolerer quatre fois le budget, et par un plafond fixe plutot que par le temps
restant. Un timeout de 240 s ne peut pas faire respecter un budget de 60 s.

## 3. Trou n°2 — le verificateur de citations n'etait pas compte du tout

`LlmGroundingChecker` (`generation/grounding.py:130`) detient sa **propre**
reference au client et l'appelle **une fois par citation**, via
`check_grounding()` dans `answering.py`. Le compteur, lui, etait incremente
une seule fois, dans `compose`.

| Citations dans la reponse | Appels modele reels | Comptes |
|---|---|---|
| 1 | 2 | 1 |
| 4 | 5 | 1 |

La limite de six appels n'etait donc pas tant depassee que **non comptee**.
C'est le trou le plus serieux des deux : le premier laissait filer le temps,
celui-ci rendait le compteur faux.

## 4. Le correctif — compter la ou la depense a lieu

Les deux trous se referment au meme endroit : le client. `MeteredVlmClient`
(`src/maintidoc/agent/metering.py`) implemente le protocole `VlmClient`,
enveloppe le client reel, et a chaque appel :

1. `spend_model()` — l'appel est compte, **d'ou qu'il vienne** ;
2. `check_time()` avant ;
3. le timeout du transport est reduit au **temps restant** du budget ;
4. `check_time()` **apres** — la verification que le code d'origine ne faisait
   pas, et le seul moment ou l'on sait si une generation de 163 s tenait
   dans 60 s.

Un appel ne peut plus etre emis sans etre compte, y compris depuis du code
ecrit plus tard qui n'entendra jamais parler du budget. C'est ce qui distingue
cette correction d'une verification ajoutee a chaque appel : elle n'est pas a
maintenir.

`compose` ne fait plus `spend_model()` : compter aux deux endroits
facturerait deux fois le premier appel et continuerait de manquer ceux du
verificateur. Le noeud attrape desormais `BudgetExceeded` **autour** de
`answer()`, puisque l'exception remonte maintenant de l'interieur.

### Un plancher proportionnel, pas une constante

Premiere version : refuser l'appel en dessous de `min_seconds = 5.0`, pour
qu'un budget presque epuise ne devienne pas une erreur de transport illisible
— qui enverrait quelqu'un deboguer Ollama a cause d'une limite que nous avons
nous-memes imposee. Les tests ont montre que la constante etait fausse : 5 s
represente un douzieme des 60 s du sujet, mais **davantage que le budget
entier** dans un test qui fixe un dixieme de seconde, ou elle refusait tous
les appels avant de les emettre. Le plancher est donc devenu une fraction du
budget (5 %, plafonnee a 5 s).

## 5. Tests — `tests/test_phase3_budgets.py`

**15 tests.** Chacun porte sur un defaut qui a existe, pas sur une propriete
evidente.

| Test | Ce qu'il verrouille |
|---|---|
| `test_time_is_checked_after_the_call_not_only_before` | **le trou n°1** |
| `test_a_call_that_fits_is_not_penalised` | pas de faux positif |
| `test_the_deadline_is_narrowed_to_what_the_budget_allows` | 240 s -> temps restant |
| `test_the_deadline_shrinks_as_the_budget_is_consumed` | la borne suit la consommation |
| `test_a_call_is_refused_when_too_little_time_remains` | aucun appel sans espoir |
| `test_a_timeout_on_an_exhausted_budget_is_reported_as_a_budget_failure` | pas de fausse panne |
| `test_a_transport_failure_with_budget_left_stays_a_transport_failure` | pas de faux budget |
| `test_the_clock_excludes_time_spent_waiting_for_a_human` | §9, attente humaine exclue |
| `test_every_call_is_counted_wherever_it_comes_from` | le comptage est au client |
| `test_the_grounding_checker_spends_the_same_budget` | **le trou n°2** |
| `test_an_empty_bundle_spends_nothing` | pas de preuve, pas d'appel |
| `test_meter_without_a_budget_changes_nothing` | chemin hors agent intact |
| `test_meter_does_not_wrap_twice` | pas de double facturation |
| `test_the_metered_client_keeps_the_model_name` | les rapports citent le modele |
| `test_a_client_without_a_timeout_is_still_metered` | le stub reste mesure |

### Verification que le test attrape bien le defaut

Un test de non-regression qui n'echoue pas contre le code fautif ne prouve
rien. La verification a ete faite en retirant le `check_time()` final :

```
===== avec la verification finale RETIREE (le defaut d'origine) =====
FAILED tests/test_phase3_budgets.py::test_time_is_checked_after_the_call_not_only_before
1 failed, 14 passed
===== retablie =====
15 passed
```

## 6. Effet de bord : un test existant a revele le piege

`test_the_model_call_budget_stops_composition` (phase 7) est passe au rouge :
il construisait un `Answerer` **non mesure**, et ne passait donc que grace au
comptage dans le noeud que nous venions de retirer.

C'est exactement le point. Le budget vit dans l'**etat** (une execution), le
client dans le **graphe** (toutes les executions) : le cablage doit donc se
faire la ou le budget est cree. `agent/cli.py` construit desormais le budget
**avant** le client, puis `meter(client, budget)`, et passe le client mesure
**au `Answerer` et au `LlmGroundingChecker`** — la meme instance, donc un seul
compteur pour les deux. Le harnais de test (`_answerer(..., budget=...)`)
reproduit ce cablage.

## 7. Etat

| Critere §9 | Avant | Apres |
|---|---|---|
| 3 appels MCP | applique | applique |
| 3 tours de recuperation | applique | applique |
| 6 appels modele | **fausse comptabilite** | applique au client |
| 60 s hors attente humaine | **verifie a l'entree seulement** | verifie a l'entree et a la sortie, et borne le transport |

Suite complete : **214 passed, 21 deselected** (192 avant la phase 2).

## 8. Ce qui reste pour la phase 3

La qualification de bout en bout, qui exige l'index reel :
trois sorties du graphe (`answer` / `clarify` / `draft_ticket`), arret
declenche par budget sur une vraie generation, reprise apres interruption
humaine. Les mesures de la phase 2 les precedent.
