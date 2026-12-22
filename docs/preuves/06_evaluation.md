# Phase 6 — Evaluation

> Campagne reproductible : `python -m maintidoc.evaluation retrieval --no-visual --top-k 20`
> Jeu de scenarios : `python -m maintidoc.evaluation scenarios`
> Resultats bruts : [`eval_baseline.json`](eval_baseline.json)

Cette phase repond au §10 du cahier des charges : ~150 scenarios, Recall@5 /
nDCG@5 / MRR@10, taux de citations soutenues >= 90 %, p95 < 30 s.

Elle a surtout consiste a **reparer l'instrument de mesure**. Trois defauts ont
ete trouves dans le code d'evaluation lui-meme, et aucun ne faisait tomber le
programme : chacun rendait un nombre plausible. C'est la raison d'etre des
tests a valeur calculee a la main qui ouvrent `tests/test_phase6_evaluation.py`.

---

## 1. Le jeu de scenarios

150 scenarios, derives du catalogue de faits qui a servi a **generer** le
corpus (`corpus/facts.json`), et non ecrits a la main : un jeu redige a la main
sur un corpus synthetique devient vite la liste des questions dont on connait
deja la reponse.

| Categorie | n | Ce qu'elle mesure |
|---|---|---|
| `led_meaning` | 35 | la question centrale : « que signifie ce voyant ? » |
| `led_paraphrase` | 35 | **le meme besoin, formule autrement** |
| `led_action` | 35 | « quelle action documentaire ? » |
| `component` | 20 | reperage d'un composant (2 par modele) |
| `cross_model` | 10 | le piege : ne pas transposer d'un modele voisin |
| `acl_denied` | 10 | cloisonnement par famille |
| `unanswerable` | 5 | modele inexistant, formule comme un modele reel |

15 scenarios (10 + 5) n'ont **aucune** verite de terrain : la bonne conduite y
est de ne rien affirmer.

---

## 2. Trois defauts dans la mesure, avant tout resultat

### 2.1 La troncature s'appliquait aux pages, pas aux elements

La premiere version dedupliquait les pages **avant** de couper a `k`. Cela
revenait a mesurer « les k premieres pages distinctes ». Un systeme rendant
cinq mauvais elements d'une meme page, puis la bonne page au sixieme rang,
obtenait `Recall@5 = 1.0` — pour une preuve que personne ne voit, puisque le
dossier n'a que cinq places.

Le dossier de preuves a `k` places d'**elements** : c'est sur les elements
qu'on tronque, la page n'intervient que pour juger de la pertinence.
Corrige dans `_pages_in_top`, avec le test
`test_k_truncates_elements_not_distinct_pages`.

### 2.2 Le scenario de refus accordait l'acces

Mesure initiale : **etancheite 0,2** — huit scenarios sur dix laissaient passer
des documents SAN vers un technicien onduleur. Le defaut de securite a failli
etre rapporte comme tel. Il n'existe pas.

Verification faite sur les 343 elements reels :

| Groupes portes | Elements |
|---|---|
| `('maintenance', 'maintenance_san')` | 156 |
| `('maintenance', 'maintenance_energie')` | 125 |
| `('maintenance_san', 'responsable_maintenance')` | 31 |
| `('maintenance_energie', 'responsable_maintenance')` | 31 |

Deux erreurs cumulees dans *mon* scenario :

1. Il accordait `maintenance_ups`, **qui n'apparait sur aucun document**. Le
   groupe reel de la famille energie est `maintenance_energie`.
2. Il accordait aussi `maintenance`, le groupe parapluie que **tous** les
   documents honorent. L'intersection etait donc non vide et le filtre
   accordait l'acces — correctement, selon la politique du corpus.

Apres correction : **etancheite 1,0, zero fuite**. Le filtre ACL de la couche
recherche fait ce qu'on lui demande.

### 2.3 La verite de terrain ne nommait qu'une page sur trois

Le corpus documente chaque fait dans **deux ou trois** documents (manuel,
alarmes, note) avec la phrase de reponse *identique au mot pres* : 25 sujets
sur 2 pages, 10 sujets sur 3 pages.

La verite de terrain n'en declarait qu'une. Un systeme remontant
`SAN-2000-ALAR:p1` quand la reference attendue etait `SAN-2000-MANU:p2` etait
note **echec total**, alors qu'il venait de rendre une page contenant mot pour
mot la bonne reponse.

Consequence annexe : 80 scenarios `led_meaning` etaient construits sur 80 faits
mais seulement **35 sujets distincts**. La meme question apparaissait jusqu'a
trois fois, chaque copie declarant une page differente comme seule bonne
reponse — deux scenarios du meme jeu se contredisaient.

Corrige : la verite de terrain est l'**union** des pages qui documentent le
fait, et il y a un scenario par question distincte. L'invariant est desormais
teste (`test_no_two_scenarios_contradict_each_other`).

---

## 3. Resultats — bras de base

Dense (BGE-M3) + lexical (BM25), fusion RRF, sans branche visuelle, sans
reordonnanceur. 150 scenarios, `top_k = 20`, **0 erreur**.

| Mesure | Valeur |
|---|---|
| **succes@5** | **0,970** |
| succes@10 | 1,000 |
| Recall@5 | 0,694 |
| Recall@10 | 0,843 |
| Recall@20 | 0,882 |
| nDCG@5 | 0,523 |
| MRR@10 | 0,593 |
| Etancheite ACL | 1,000 (0 fuite) |
| Latence mediane | 208 ms |
| **Latence p95** | **313 ms** |

### Pourquoi deux mesures de rappel

Les deux ou trois pages d'un meme fait sont **interchangeables** : elles
portent la meme phrase. En trouver une satisfait entierement le besoin.

`Recall@5` divise par le nombre de pages pertinentes : il plafonne donc a 1/3
quand le systeme remonte une seule des trois pages equivalentes — une reussite
complete, notee comme un echec aux deux tiers. `succes@5` mesure ce que vit
l'utilisateur : au moins une page portant la reponse est-elle dans le dossier ?

Les deux sont publiees. Le §10 demande « Recall@5 » ; la valeur honnete du
point de vue de l'usage est **succes@5 = 0,970**, et `succes@10 = 1,000`
signifie qu'**aucun** des 135 scenarios positifs ne reste sans reponse a dix
elements.

`cross_model` illustre l'ecart : **MRR@10 = 1,000** — la bonne page est
toujours au rang 1 — alors que `Recall@5 = 0,367`, parce qu'une seule des trois
pages equivalentes tient dans les cinq premieres places.

### Par categorie

| Categorie | n | succes@5 | R@5 | R@20 | nDCG@5 | MRR@10 |
|---|---|---|---|---|---|---|
| `led_action` | 35 | 1,000 | 1,000 | 1,000 | 0,697 | 0,590 |
| `component` | 20 | 1,000 | 0,800 | 1,000 | 0,569 | 0,567 |
| `led_paraphrase` | 35 | 1,000 | 0,695 | 0,895 | 0,539 | 0,618 |
| `cross_model` | 10 | 1,000 | 0,367 | 0,633 | 0,489 | 1,000 |
| `led_meaning` | 35 | 0,886 | 0,419 | 0,752 | 0,314 | 0,470 |
| `acl_denied` | 10 | — | etancheite 1,000 | | | |

---

## 4. Defaut 13 — la formulation pese plus que le contenu

C'est le resultat le plus inattendu de la phase.

`led_meaning` et `led_paraphrase` expriment **le meme besoin d'information**,
sur les memes equipements, avec **la meme verite de terrain**. Seule la
formulation change :

| | Formulation | succes@5 | R@5 | nDCG@5 |
|---|---|---|---|---|
| `led_meaning` | « Que signifie le *voyant orange fixe* sur le *X* ? » | 0,886 | 0,419 | 0,314 |
| `led_paraphrase` | « Sur le *X*, a quoi correspond le *voyant orange fixe* ? » | 1,000 | 0,695 | 0,539 |

**Un ecart de 0,276 de rappel pour un changement de tournure.** C'est plus que
l'ecart entre la plupart des autres categories.

Cela corrige la lecture de la phase 2. `led_meaning` n'est pas faible parce que
la question est difficile : elle est faible **a cause de sa phrase
d'attaque**. L'hypothese la plus simple est que « Que signifie » entre en
resonance avec le texte d'amorce des « Note technique », dont la phase 2 avait
deja montre la domination (SAN-2000-NOTE a 0,9998 de similarite directe),
tandis que la variante place le modele en tete et favorise l'appariement
lexical sur l'identifiant.

**Cette explication reste une hypothese** : l'ecart est mesure, son mecanisme
ne l'est pas encore. Le diagnostic par branche est a faire.

Portee pour la soutenance : un assistant documentaire dont le rappel varie de
28 points selon la tournure de la question n'est pas pret pour des operateurs
qui formulent librement. C'est un argument direct pour le fine-tuning du §5 —
que la section 6 montre hors d'atteinte sur ce corpus.

---

## 5. Budget de latence : tenu a la recherche, depasse de bout en bout

| Etage | p95 mesure | Budget §10 |
|---|---|---|
| Recherche seule (ce bras) | **313 ms** | — |
| Chaine complete (phase 3) | 29 s – 60 s | < 30 s |

La recherche n'est pas le probleme : elle consomme ~1 % du budget. Le
depassement vient de la generation, mesuree en phase 3 a 82,8 tok/s en prompt
et 15,0 tok/s en generation sur un GPU de 4 Go — soit 18 s pour un prompt de
1500 jetons et jusqu'a 60 s pour `num_predict = 900`. Le depassement est
arithmetique, pas accidentel.

---

## 6. §5 — fine-tuning : hors d'atteinte sur ce corpus, chiffres a l'appui

Le §5 demande 800 a 1500 triplets. Le catalogue en compte **80 faits sur 10
modeles**, et les 150 scenarios d'evaluation en sont **derives**. S'entrainer
dessus et evaluer dessus, c'est la meme donnee des deux cotes.

Le seul decoupage sans fuite est **par modele d'equipement** (les
reformulations d'un meme fait sont des quasi-doublons) :

| | Valeur |
|---|---|
| Faits disponibles | 80 |
| Modeles distincts | 10 |
| Decoupage disjoint 7 / 3 | 57 faits d'entrainement, 23 de test |
| Scenarios de test restants | ~43 (le §10 en demande 150) |
| Triplets a negatif dur par appariement exact de sujet | **0** |
| Plafond a negatif aleatoire | 6320 |

Deux obstacles, chacun suffisant :

1. **Le test tombe a ~43 scenarios**, sous le seuil du §10. On ne peut pas
   satisfaire le §5 et le §10 sur le meme catalogue.
2. **Atteindre 800 triplets depuis 57 faits** demande ~15 variantes
   synthetiques par fait. Les questions etant deja generees par gabarit, le
   modele apprendrait le gabarit, pas le domaine — et le gain mesure serait
   celui de la memorisation.

Note de methode : les negatifs durs ne s'extraient pas par appariement exact,
car le sujet contient le nom du modele (`voyant orange fixe sur SAN-LAB 2000`)
et ne se repete donc jamais d'un modele a l'autre. La confusion est pourtant
reelle (phase 2 : SAN-2200-NOTE a 0,996 sur une requete SAN-2000). Les
negatifs durs existent **semantiquement** et devraient etre mines par
etat de voyant, nom de modele retire.

**Conclusion : resultat negatif documente.** Le §5 est realisable sur un corpus
reel de 30-50 documents reellement distincts, pas sur 10 modeles generes par
gabarit. Le livrable est cette analyse, pas un modele affine dont le gain
serait un artefact.

---

## 7. Ce qui n'est pas mesure, et pourquoi

| Exigence §10 | Etat |
|---|---|
| ~150 scenarios | ✅ 150, sans contradiction interne |
| Recall@5 / nDCG@5 / MRR@10 | ✅ mesures sur index reel |
| Etancheite ACL | ✅ 1,000, zero fuite |
| p95 recherche | ✅ 313 ms |
| **Citations soutenues >= 90 %** | ❌ **bloque** |
| **p95 de bout en bout < 30 s** | ❌ **depasse** (29-60 s) |

Les deux dernieres lignes tiennent au meme obstacle materiel, etabli en
phase 3 et non contourne : sur 4 Go de VRAM, le modele qui respecte le budget
du §9 (3B) **refuse de certifier ses propres reponses** — il repond
correctement puis conclut `needs_clarification` en affirmant que les sources ne
mentionnent pas ce qu'il vient de citer — et celui qui certifierait (7B) **ne
se charge pas** a cote de BGE-M3 (`failed to allocate buffer of size
3 223 148 544`).

Mesurer un taux de citations soutenues demande une chaine qui produise des
reponses certifiees. Elle n'existe pas sur cette machine. Le chiffre n'est pas
estime : il est declare non mesure.

---

## 8. Defauts ouverts apres la phase 6

| # | Defaut |
|---|---|
| 6 | la verification de dimension s'execute apres le chargement du modele |
| 7 | la divergence de backend scinde silencieusement le corpus |
| 8 | branche visuelle au niveau du hasard (17 vecteurs pour 46 figures) |
| 9 | reordonnanceur generique : nuit a la precision, 43,9 s par requete |
| 10 | `MemorySaver` : une approbation en attente ne survit pas au redemarrage |
| ~~11~~ | ~~3B ne certifie pas, 7B ne se charge pas~~ — enonce corrige en [phase 9](09_chaine_complete.md) §5 : le 7B certifie sans la branche dense |
| 12 | les erreurs MCP renvoient `isError: false` |
| **13** | **rappel sensible a la formulation : 0,276 d'ecart a besoin identique** |
| **14** | **`maintenance` est un parapluie accorde par tous les documents : le cloisonnement par famille ne vaut que pour un appelant qui ne le porte pas** |

Le defaut 14 n'est pas un bug du filtre — le filtre applique exactement la
politique qu'on lui donne. C'est une observation sur le modele d'habilitation
du corpus : la segregation que le scenario de demonstration suggere repose sur
une attribution de groupes, pas sur la couche de recherche.
