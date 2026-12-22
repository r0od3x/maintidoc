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

---

# Qualification de bout en bout (index reel, modele reel)

Index reel (342 points texte), `qwen2.5vl` via Ollama, RTX 3050 4 Go
(3,2 Gio disponibles). Reranker desactive : la phase 2 a mesure qu'il evince
la reponse et coute 43,9 s, soit l'essentiel du budget avant generation.

## 9. Sorties obtenues sur execution reelle

| # | Issue | Duree | Appels | Ce que ca prouve |
|---|---|---|---|---|
| 1 | `budget_exceeded` | **60,387 s** | 1 modele | **le correctif du §9, en production** |
| 2 | `needs_clarification` | 34,77 s | 1 modele | reponse + verification, dans le budget |
| 3 | `needs_clarification` + MCP | 29,30 s | 1 modele, **1 MCP** | branche `consult_history` |
| 4 | `failed` | 13,05 s | 1 modele | panne d'infrastructure, arret propre |

### Sortie 1 — le budget arrete une vraie generation

```
Issue : budget_exceeded  Budget depasse : secondes de traitement (limite 60.0)
Budgets : {'model_calls': 1, 'retrieval_rounds': 1, 'elapsed_seconds': 60.387}
Parcours : check_access -> retrieve (tour 1) -> compose -> arret: budget_exceeded
```

C'est exactement le defaut de la section 2, pris sur le fait. **Avec le code
d'origine, cette execution aurait rendu `answered` a 60,4 s**, en violation
silencieuse du §9.

### Pourquoi 60 s ne suffisent pas : c'est de l'arithmetique

Debit mesure sur le 3B, RTX 3050 :

| Etape | Debit | Cout |
|---|---|---|
| Prompt | 82,8 tok/s | 1 500 tokens → **18 s** |
| Generation | **15,0 tok/s** | `num_predict=900` → **jusqu'a 60 s** |

Une reponse de pleine longueur coute donc ~78 s. Le depassement n'est pas une
variance : il est previsible au token pres.

Consequence pour le **p95 < 30 s du §10** : meme une reponse courte de 300
tokens coute 20 s de generation ; avec un dossier reduit a 2 000 caracteres
(8 s de prompt) on atteint ~28 s. **La cible du sujet n'est tenable sur 4 Go de
VRAM qu'avec un dossier reduit et des reponses breves.**

### Sortie 2 — reponse correcte, mais non certifiee

Dossier reduit a 2 200 caracteres, verification lexicale : **34,77 s**, dans le
budget. Contenu exact :

> « Le voyant orange fixe sur le SAN-LAB 2000 signifie : avertissement
> thermique sur le controleur A. Cette signification est propre a ce modele. »

C'est mot pour mot ce que dit le tableau, avec trois sources citees.

## 10. Les deux sorties non atteintes, et pourquoi

`answered` et `draft_ticket` n'ont **pas** ete obtenues sur modele reel. Le
`_after_verify` ne redige un ticket que depuis une reponse `ANSWERED` — une
reponse qui n'a pas tenu ne doit pas devenir une demande de maintenance — donc
la seconde depend de la premiere.

### Le 3B ne certifie pas ses propres reponses

Sur une question fermee dont la reponse est une phrase explicite du corpus
(« Un voyant orange impose-t-il un arret immediat ? » → « Non. »), le 3B
**repond correctement** :

> « Le voyant orange sur le SAN-LAB 2000 signifie un avertissement thermique
> sur le controleur A. **Il n'impose pas un arret immediat.** »

puis rend `needs_clarification` en se justifiant ainsi :

> « Il n'y a pas de mention directe sur le voyant orange sur le SAN-LAB 2000
> dans les sources fournies. »

**C'est faux, et cela contredit la phrase qu'il vient d'ecrire.** Releve
`top_k` de 6 a 14 pour verifier que ce n'etait pas le tableau manquant :
verdict inchange. Ce n'est donc ni la recuperation ni le prompt, mais une
limite de capacite du modele 3B.

### Le 7B ne se charge pas a cote de la recuperation

| Configuration | Tampon hote reclame | Resultat |
|---|---|---|
| 7B + BGE-M3 + CLIP | 3 223 148 544 o (3,2 Go) | OOM |
| 7B + BGE-M3 (sans CLIP) | 1 288 535 040 o (1,29 Go) | OOM |

Retirer CLIP divise le besoin par 2,5 — et ne suffit pas. Sur cette machine
(15,8 Go de RAM, 4 Go de VRAM) **le 7B ne coexiste pas avec les encodeurs de
recuperation dans le meme processus**, alors qu'il tournait seul en phase 0
(162,9 s).

### Le resultat a retenir

Sur 4 Go de VRAM : **le modele qui tient le budget du §9 ne certifie pas ses
reponses, et celui qui les certifierait ne se charge pas.** C'est une
validation de l'hypothese materielle du §11 plus nette que la seule latence, et
elle est mesuree des deux cotes.

> **Corrige en phase 9 — lire la suite avec cette reserve.** La seconde moitie
> de cette conclusion est fausse. Le 7B ne plantait pas a cause de sa taille,
> mais **uniquement a cote de BGE-M3** : les deux mesures ci-dessus portent
> toutes les deux sur une configuration ou l'encodeur dense est charge. Avec
> `--no-dense` — l'encodeur dense n'est alors jamais charge — le 7B certifie
> ses reponses en **33 a 39 s**. Le dense n'est pas coupe parce qu'il serait
> mauvais (il trouve plus : succes@5 0,970 contre 0,911) mais parce qu'il
> occupe la memoire dont le modele a besoin.
> Voir [09_chaine_complete.md](09_chaine_complete.md) §5.
>
> L'erreur de raisonnement vaut d'etre nommee : les deux configurations
> testees ne differaient que par CLIP, jamais par BGE-M3. Conclure « le 7B ne
> coexiste pas avec les encodeurs » depuis deux mesures qui gardent toutes
> deux le plus gros d'entre eux, c'est generaliser au-dela de ce qui a ete
> varie.

Le graphe lui-meme n'est pas en cause : son enchainement, l'interruption et la
reprise sont verrouilles par les tests unitaires, qui les exercent sur un
modele scripte. Ce qui manque est une execution reelle, pas une preuve de
correction.

## 11. Deux limites relevees pendant la qualification

1. **Le point de reprise n'est pas durable.** `MaintiDocGraph` utilise
   `MemorySaver` : une approbation en attente ne vit que dans le processus qui
   l'a creee et ne survit pas a un redemarrage. L'interruption est
   structurellement correcte, mais « aucune creation sans approbation » est
   une promesse a tenir aussi apres une coupure. Un `SqliteSaver` s'impose
   avant le deploiement de la phase 7.

2. **Types non enregistres au checkpoint.** LangGraph signale la
   deserialisation de `Principal`, `BudgetTracker`, `Modality`,
   `RetrievalBranch` et `EvidenceBundle`, et annonce qu'il la bloquera. A
   traiter en meme temps que le point precedent.
