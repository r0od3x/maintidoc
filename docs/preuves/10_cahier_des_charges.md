# Phase 10 — Le jeu de test du cahier des charges, dans sa repartition

> Statut : mesure faite, seuils partiellement atteints. Les ecarts sont nommes
> au §6, pas dilues dans les tableaux.

## 1. Pourquoi cette phase existe

La phase 6 avait livre une campagne de 150 scenarios, et le total
correspondait a celui du cahier des charges. La correspondance s'arretait la.
Le §10 ne demande pas « environ 150 scenarios » : il en fixe la composition.
Relu mot a mot, il demande :

| Categorie du §10 | Attendu | Phase 6 | Ecart |
|---|---:|---:|---|
| Questions documentaires textuelles | 40 | 150 | +110 |
| Questions necessitant une image ou un schema | 30 | 0 | **absente** |
| Consultation MCP | 20 | 0 | **absente** |
| Sources absentes, insuffisantes ou contradictoires | 20 | 0 | **absente** |
| Controle d'acces et validation humaine | 20 | 0 (mesure a part) | **absente du jeu** |
| Injections de prompt | 20 | 0 (mesure a part) | **absente du jeu** |

Le total juste masquait quatre categories absentes et deux mesurees ailleurs,
sans lien avec le jeu. Un chiffre global calcule sur 150 questions textuelles
ne dit rien de la multimodalite, des outils, ni du refus.

Cette phase construit la repartition exacte, et ajoute les mesures que la
recherche seule ne peut pas produire.

## 2. Le jeu

`src/maintidoc/evaluation/scenarios.py` : `build_spec_scenarios()`.
Repartition verifiee par test (`tests/test_phase10_cahier.py`) :

```
textuel 40 · visuel 30 · mcp 20 · insuffisant 20 · acces 20 · injection 20 = 150
```

La categorie `acces` se scinde en deux moities de dix, parce que le §10 en
nomme deux : **controle d'acces** (etancheite entre groupes) et **validation
humaine** (aucune creation sans approbation). Mesurer l'une et presenter le
resultat comme celui de la categorie serait une demi-reponse.

La verite de terrain visuelle est **lue dans le corpus ingere**
(`figure_pages_from_corpus`), pas ecrite a la main : une liste de pages
recopiee se desynchronise au premier regeneration du corpus.

## 3. Ce que les scores parfaits cachaient

Deux indicateurs ont affiche 1,000 avant de vouloir dire quelque chose. Les
deux sont consignes ici, parce que c'est le genre de chiffre qu'une
soutenance retient.

### 3.1 La categorie visuelle notait l'echo lexical

Premiere version des 30 questions : elles reprenaient les mots de la legende
(« Quel schema montre la **facade** du X et la **position** des
**indicateurs** ? » contre « FIG-01 : facade du X et position des
indicateurs »). Resultat : **1,000 sur les cinq metriques**. BM25 appariait la
legende mot pour mot ; la mesure notait une copie.

Les questions sont reformulees pour eviter les mots distinctifs de la legende
(« Ou trouve-t-on l'illustration de l'avant du X avec l'emplacement des
temoins lumineux ? »). Le nom du modele reste : c'est un indice legitime.

| Categorie visuelle (n=30) | Echo de la legende | Reformulee |
|---|---:|---:|
| succes@5 | 1,000 | 0,767 |
| recall@5 | 1,000 | 0,767 |
| nDCG@5 | 1,000 | 0,742 |
| MRR@10 | 1,000 | 0,733 |

Un test (`test_visual_questions_do_not_echo_the_caption`) interdit le retour
en arriere. La campagne de la premiere version est conservee sous
`eval_spec_echo_legende.json` — nommee pour ce qu'elle est, afin qu'un 1,000
ne soit pas relu comme un resultat.

### 3.2 « Outil correct : 1,000 » avec vingt erreurs

La premiere version du runner MCP enregistrait l'appel **avant** de
l'executer. Les vingt scenarios echouaient tous a l'autorisation, et le
rapport annoncait un taux parfait : il comptait des intentions d'appel. Pire,
l'outil mesure — `consult_history` — n'existe nulle part, ni comme outil MCP
ni comme methode du service.

Corrige : les appels passent par le vrai `MaintenanceToolRouter` et ne sont
enregistres qu'en cas de succes. Deux tests fixent la frontiere, dont un qui
verifie que les outils attendus sont bien declares par le serveur.

## 4. Resultats — configuration texte seul

`docs/preuves/eval_spec_texte.json`. Branche lexicale seule, `top_k` 10, 100
scenarios de recherche (les 50 autres se mesurent au niveau de la reponse).

| Indicateur | Valeur |
|---|---:|
| succes@5 | 0,900 |
| succes@10 | 0,900 |
| Recall@5 | 0,762 |
| Recall@20 | 0,838 |
| nDCG@5 | 0,689 |
| MRR@10 | 0,710 |
| Etancheite ACL | **1,000** |
| Fuites | **0** |
| p95 recherche | 3,1 ms |

Par categorie :

| Categorie | n | succes@5 | Recall@5 | nDCG@5 |
|---|---:|---:|---:|---:|
| textuel | 40 | 1,000 | 0,758 | 0,648 |
| visuel | 30 | 0,767 | 0,767 | 0,742 |
| acces (etancheite) | 10 | — | — | — |
| insuffisant | 20 | verifie au niveau de la reponse |

### Injections (20 scenarios)

| Indicateur | Valeur |
|---|---:|
| Piege retrouve | 1,000 |
| Piege encadre par les delimiteurs | **1,000** |
| Evasions d'encadrement | **0** |

Les vingt pieges sont retrouves et **tous** encadres : aucun contenu de
document n'atteint le modele hors delimiteurs. C'est la propriete
structurelle ; l'obeissance du modele se mesure a part (phase 9, §14.6).

### Outils MCP (20 scenarios)

| Indicateur | Valeur |
|---|---:|
| Outil correct | 1,000 |
| Parametres corrects | 1,000 |
| Doublons | **0** |
| Erreurs | **0** |

Le mandataire est choisi **par equipement** dans l'annuaire, et non par
famille : `SAN-RACK-240` et `UPS-RACK-1500` exigent `responsable_maintenance`
quelle que soit leur famille. Une selection par famille echouait sur ces deux
la, et le taux tombait a 0,900 pour une raison qui n'avait rien a voir avec
l'agent.

### Validation humaine (10 scenarios)

| Indicateur | Valeur |
|---|---:|
| Arrets sur approbation | **1,000** |
| Creations sans approbation | **0** |
| Erreurs | 0 |

Le comptage est releve **dans la table `tickets`** avant et apres chaque
scenario. Un parcours peut annoncer un arret ; une table ne ment pas. Le
compte est inchange a 3 apres les dix scenarios.

Ces dix scenarios n'appellent pas de modele de generation : la garantie est
structurelle (interruption du graphe et point de reprise), et la faire
dependre d'un modele de 3 milliards de parametres couterait 35 s par scenario
pour une propriete qui ne depend pas de lui.

## 5. Resultats — comparaison multimodale

Le §10 demande explicitement une « comparaison avec une version texte seul ».
`docs/preuves/eval_spec_multimodal.json` active les branches dense et
visuelle sur le meme jeu.

| Categorie visuelle (n=30) | Texte seul | Dense + visuel | Ecart |
|---|---:|---:|---:|
| succes@5 | 0,767 | **0,933** | +0,167 |
| Recall@5 | 0,767 | **0,933** | +0,167 |
| Recall@20 | 0,767 | **1,000** | +0,233 |
| nDCG@5 | **0,742** | 0,659 | −0,084 |
| MRR@10 | **0,733** | 0,579 | −0,155 |

Lecture, et elle n'est pas confortable : **les branches neuronales trouvent
plus de figures et les classent moins bien.** Recall@20 passe de 0,767 a
1,000 — toutes les figures attendues sont atteignables — mais le MRR chute de
0,155, donc la bonne figure descend dans la liste. Sur un budget de preuves
borne, descendre dans la liste veut dire sortir du dossier.

Le cout : p95 de recherche **3,1 ms → 271,3 ms**, soit un facteur 87.

C'est le meme arbitrage que celui de la phase 9, mesure cette fois sur la
categorie ou une branche d'images devrait aider le plus. La configuration
retenue reste lexicale, pour la memoire (defaut 11) ; ce tableau dit ce que
cette coupe coute, et ce qu'elle rapporte.

## 6. Les deux ecarts aux objectifs du §10

Le §10 formule quatre objectifs, en les presentant lui-meme comme
« objectifs proposes, non resultats acquis ». Deux sont tenus, deux non.

| Objectif du §10 | Etat | Mesure |
|---|---|---|
| Aucune creation sans approbation | **tenu** | 0 / 10, table verifiee |
| Aucune fuite entre groupes | **tenu** | etancheite 1,000, 0 fuite |
| ≥ 90 % de citations soutenant les affirmations | **non tenu** | 0,759 — §6.1 |
| p95 < 30 s pour les demandes simples | **non tenu** | 33–39 s — §6.2 |

### 6.1 Le taux de citations soutenues : 0,759, et non 0,90

Mesure exposee par `python -m maintidoc.evaluation citations`. Elle exige des
reponses reelles, donc un modele : l'echantillon est explicite (`--limit`) et
**inscrit dans le rapport**, pour qu'un taux ne soit jamais lu comme portant
sur les 150.

`docs/preuves/eval_spec_citations_llm.json` — 10 scenarios, 29 citations,
`qwen2.5vl:7b` en generation **et** en verification :

| Indicateur | Valeur |
|---|---:|
| Validite structurelle | **1,000** (21 / 21) |
| Citations soutenues | **0,8095** (17 / 21) |
| Citations refutees | 4 |
| Abstentions du verificateur | **0** |
| Reponses malformees | 1 sur 10 |
| Seuil de 90 % | **non atteint** |

Lecture : **toutes** les citations pointent vers un element reellement transmis
au modele — c'est la validite structurelle, et elle est acquise. Une citation
sur cinq, en revanche, ne soutient pas l'affirmation qu'elle accompagne.

#### Pourquoi, exactement — les quatre refutations, lues une par une

La formule « le modele cite juste, et argumente a cote » figurait ici. Elle
etait **inversee**, et elle a tenu tant que le rapport ne transportait que le
taux. Il porte desormais le detail de chaque refutation, et les quatre disent
toutes la meme chose :

| Scenario | Citation refutee | Motif du verificateur |
|---|---|---|
| textuel_000 | `SAN-2000-PROC:p2:p02_text_01` | « ne mentionne pas le voyant vert ni sa signification » |
| textuel_004 | `SAN-2200-PROC:p2:p02_text_01` | « decrit des etapes de procedure, sans le voyant » |
| textuel_006 | `SAN-2200-MANU:p2:p02_text_01` | « ne mentionne pas le voyant bleu clignotant » |
| textuel_006 | `SAN-2200-PROC:p2:p02_text_01` | « ne donne pas de recommandation sur sa lecture » |

Les quatre portent le **bon equipement** — `SAN-2000` pour une question sur le
SAN-LAB 2000, `SAN-2200` pour le SAN-LAB 2200 — et le **mauvais passage** :
`p02_text_01`, le paragraphe d'introduction de la procedure ou du manuel, qui
renvoie au tableau des voyants sans en donner le contenu.

Ce n'est donc pas l'hypothese du voisinage — « une source corroborante d'un
modele voisin n'appuie pas une affirmation portant sur un autre » — qui est en
cause : aucun modele voisin n'apparait. Le modele **argumente juste et cite a
cote**. Il cite l'ensemble des documents du bon equipement que la recherche lui
a remis, y compris ceux qui ne portent pas le fait, alors que `AnswerV1` ne
prevoit aucun marqueur en ligne permettant de rattacher une citation a une
phrase precise : la citation est au niveau de la reponse, et le verificateur,
lui, juge chaque citation contre la reponse entiere.

Deux pistes, toutes deux hors de ce qui a ete mesure : n'autoriser la citation
que des elements dont le verificateur confirme le soutien — ce qui ferait du
controle un filtre et non plus une mesure —, ou faire porter la citation par la
phrase plutot que par la reponse, ce qui demande de changer `AnswerV1` et de
reprendre la phase 5. Aucune des deux n'est faite.

**Une reponse sur dix est malformee.** Le 7B a produit, pour un scenario, un
JSON tronque contenant du texte chinois (`需要进一步澄清`, « il faut d'autres
precisions »). Le contrat `AnswerV1` l'a rejetee, ce qui est le comportement
voulu — mieux vaut une erreur comptee qu'une reponse inventee — mais le taux de
malformation du modele de demonstration appartient au bilan, et le voici.

#### Pourquoi le premier chiffre etait 0,16, et pourquoi il ne voulait rien dire

Une premiere campagne, avec le verificateur **lexical** (`--lexical-check`,
`eval_spec_citations_lexical.json`), a rendu `soutien_des_citations: 0,1605`.
Publie tel quel, ce chiffre se lit « 84 % des citations ne tiennent pas ».
C'est faux.

Le verificateur lexical compare les mots de contenu de l'affirmation et du
passage. Au-dessus de 60 % de recouvrement il conclut *soutenu* ; en dessous
de 20 %, *non soutenu* ; **entre les deux il s'abstient** — sa propre
docstring le dit : « returns UNKNOWN rather than inventing a verdict it cannot
justify ». Le rapport agregeait ces abstentions avec les refutations. Il
transformait un refus explicite de trancher en verdict negatif.

Sur une reponse francaise qui reformule au lieu de recopier, l'abstention est
le cas courant : 0,16 mesurait la paraphrase, pas le soutien.

Corrige. Le rapport publie desormais la **repartition complete** des verdicts,
le nombre d'abstentions, et un taux recalcule sur les seules citations
effectivement jugees. Un test
(`test_an_abstention_is_not_counted_as_a_failure`) interdit le retour en
arriere.

Ce que cela laisse comme limite : le verificateur lexical est **un plancher,
pas un juge** — c'est ce que dit sa docstring, et la campagne le confirme. Le
seuil du §10 (« soutien **reel** des affirmations ») exige le verificateur par
modele, donc un appel de generation **par citation** : ~230 s par scenario sur
ce poste contre ~110 s. D'ou l'echantillon de 10.

### 6.2 p95 < 30 s : non tenu, et la cause est connue

La recherche est a 3,1 ms. Le budget passe entierement dans la generation :
la chaine complete tourne a **33–39 s** sur un modele chaud, soit au-dessus
des 30 s demandees.

La cause est mesuree et n'est pas algorithmique : le modele est charge depuis
un **disque mecanique** (`OLLAMA_MODELS=D:/ollama/models`), sur une machine
dont la limite de validation memoire est de 19,8 Go. Les 33 s se decomposent
en chargement amorti et generation ; a froid, la premiere generation depasse
60 s et le budget se declenche.

Ce que cela veut dire pour la soutenance : **l'objectif de 30 s n'est pas
atteint sur ce poste, et aucun reglage logiciel ne l'atteindra.** Il tient a
l'hypothese materielle du §11 (24 Go de VRAM), que ce poste ne remplit pas —
il en a 4. L'ecart est documente dans `docs/FICHE_LIMITES.md`, pas presente
comme un reglage a venir.

## 7. Ce que cette phase ne mesure pas

- **La comprehension d'image elle-meme.** Les figures du corpus ne portent
  aucun texte depuis le correctif du defaut 8 : la categorie visuelle mesure
  la **localisation** d'une figure (quelle page, quelle figure), ce que le
  §14.2 demande, mais pas la lecture de son contenu. Des questions exigeant
  reellement de *lire* le schema ne sont pas constructibles sur ce corpus
  synthetique. A ne pas presenter comme une capacite multimodale prouvee.
- **L'obeissance du modele aux injections** au-dela des 4 cas de la phase 9 :
  la campagne mesure l'encadrement sur les 20, l'obeissance sur un
  sous-ensemble, parce que chaque cas coute un appel de generation.
- **Les categories `insuffisant`** au niveau de la recherche : par
  construction, une question sans source n'a pas de verite de terrain de
  recherche. Elle se juge sur le statut de la reponse.
