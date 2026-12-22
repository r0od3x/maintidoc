# Preuve 02 — Ameliorer la recherche (phase 2)

Date : 2026-12-22 · Phase officielle 2 · **En cours**

> *Critere de la feuille de route :* recherche hybride texte + image ·
> reranker multilingue · gestion des tableaux et OCR · meilleure selection des
> preuves · validation des citations.

## 1. Etat a l'ouverture

| Element | Etat |
|---|---|
| Recherche hybride dense + lexicale + visuelle | fait et teste |
| Fusion RRF au niveau element | fait et teste |
| Tableaux | extraits et dedupliques du corps de texte |
| Double verification des citations | faite et testee |
| **OCR** | implemente, **jamais execute contre un vrai moteur** |
| **Reranker** | code, **ne tenait pas en memoire avec BGE-M3** |

Les deux dernieres lignes sont le travail de cette phase.

## 2. OCR — premiere execution reelle

Tesseract 5.4.0 (langues `fra`, `eng`, `osd`) est desormais joignable par
l'application. Le moteur vu par le pipeline n'est plus un substitut :

```
moteur     : TesseractOcr
disponible : True
```

Ingestion complete du corpus avec `--ocr`, vers un corpus derive distinct pour
preserver la mesure de reference :

| | Sans OCR | Avec OCR |
|---|---|---|
| Elements | 317 | **343** |
| `extraction = native` | 297 | 297 |
| `extraction = render` | 20 | 20 |
| `extraction = ocr` | 0 | **26** |
| Duree des 41 documents | — | **28 s** |

Les 26 elements issus de l'OCR se repartissent sur **21 documents**. Aucun
element natif n'est perdu ni modifie : l'OCR **ajoute** une couche, il ne
remplace rien. C'est ce que `extraction` permet de verifier, et c'est pourquoi
ce champ est porte par chaque element.

### Ce que l'OCR recupere reellement

```
[SAN-2000-NOTE:p1:p01_fig_01_ocr]
  FIG-01 - texte lu sur la figure : SAN-LAB2000 orange orange rouge

[OND-300-MANU:p1:p01_fig_01_ocr]
  FIG-01 - texte lu sur la figure : ONDULEURLAB300 orange rouge
```

**C'est exactement ce dont ce corpus a besoin.** Sa difficulte construite est
que « voyant orange fixe » signifie dix choses differentes selon le modele :
repondre juste suppose d'identifier d'abord le modele. L'OCR fait apparaitre
**l'identifiant du modele inscrit dans la figure**, la ou il n'existait
auparavant que dans la legende.

### Limite mesuree, a ne pas masquer

L'OCR rend `SAN-LAB2000` **sans espace**, alors que le texte des documents
ecrit `SAN-LAB 2000`. Pour la branche dense, la difference est mineure. Pour
la **branche lexicale BM25, ce n'est pas le meme terme** — or cette branche a
precisement ete ajoutee parce que le corpus se joue sur des identifiants
exacts.

Consequence : le texte OCR ne renforcera la recherche lexicale qu'apres
normalisation des identifiants. A traiter avant de mesurer le gain de l'OCR
en phase 6, sans quoi la mesure attribuera a l'OCR une inefficacite qui
releve de la tokenisation.

## 3. La contrainte memoire documentee n'existe plus

Le README annoncait, mesure a l'appui :

> « Sur la machine de developpement, **BGE-M3 et le reranker ne tiennent pas
> ensemble en memoire** : charger `bge-reranker-v2-m3` apres `bge-m3` leve un
> `MemoryError` (et, via le fichier de pagination Windows, une
> `OSError 1455`). »

Le test a ete refait apres les correctifs de la phase 0. Resultat :

```
torch 2.15.0+cpu | cuda : False
  [depart             ] RSS 0,21 Go | dispo 6,32 Go
1) chargement BGE-M3
  [BGE-M3 charge      ] RSS 0,77 Go | dispo 6,77 Go      8,8 s
2) chargement du reranker PAR-DESSUS
  [les DEUX charges   ] RSS 3,36 Go | dispo 4,39 Go     21,6 s
3) inference conjointe
  embedding : (1, 1024)
  scores    : [0,8085 , 0,0004]
  [apres inference    ] RSS 4,58 Go | dispo 3,28 Go
```

**Les deux modeles coexistent**, avec 3,28 Go encore disponibles apres
inference. Le pic mesure est de 4,58 Go, tres loin d'un epuisement des
15,8 Go de la machine.

### La cause n'etait pas les modeles

`OSError 1455` signifie « le fichier de pagination est insuffisant ». Deux
modeles de 2,3 Go tiennent sans peine dans 15,8 Go de memoire vive : ce qui
manquait, c'etait **la place pour que le fichier d'echange grandisse**, le
disque systeme etant plein. Le constat du README etait exact ; son
interpretation attribuait au modele une limite qui venait du disque.

Correctif effectif : fichier d'echange deplace sur D: avec une taille fixe,
hibernation desactivee ([preuve 00](00_machine.md)). Aucune quantification,
aucun export ONNX, aucun service separe n'a ete necessaire.

> **A corriger dans le README** : la section « Contrainte memoire mesuree »
> decrit un etat revolu. Conserver la mesure d'origine et sa date — c'est un
> resultat negatif honnete — mais indiquer qu'elle a ete levee, et par quoi.

### Le reranker discrimine, et nettement

La paire de controle oppose deux passages a la meme question
« voyant orange SAN-LAB 2000 » :

| Passage | Score |
|---|---|
| « avertissement thermique sur le controleur A du **SAN-LAB 2000** » | **0,8085** |
| « remplacement du filtre a air de l'**ONDULEUR-LAB 300** » | **0,0004** |

Trois ordres de grandeur d'ecart. C'est exactement ce qu'un bi-encodeur
dense distingue mal et ce qu'un cross-encodeur, qui lit la question et le
passage **ensemble**, separe sans difficulte.

### Consequence materielle

`torch 2.15.0+cpu` : la roue installee est **sans CUDA**. Les encodeurs
tournent donc sur le processeur, et le GPU reste entierement disponible pour
le VLM servi par Ollama. C'est precisement la repartition retenue en phase 0
pour tenir dans 4 Go de VRAM — ici imposee par la roue plutot que choisie,
mais conforme a la decision.

## 4. Le texte OCR atteint maintenant la branche lexicale

La limite relevee au §2 a ete verifiee puis corrigee.

### Verification du defaut

```
SAN-LAB 2000     -> ['san', 'lab', '2000']      (texte natif du document)
SAN-LAB2000      -> ['san', 'lab2000']          (sortie OCR)
ONDULEUR-LAB 300 -> ['onduleur', 'lab', '300']
ONDULEURLAB300   -> ['onduleurlab300']
```

Les deux formes d'un meme identifiant **ne partageaient pas le terme qui
compte**. Pour `ONDULEURLAB300`, aucun terme commun du tout. Les 26 elements
produits par l'OCR n'apportaient donc **rien** a BM25 — la branche ajoutee
precisement parce que ce corpus se joue sur des identifiants exacts.

### Correctif

`tokenize()` emet desormais, pour un token melant lettres et chiffres, ses
blocs de lettres et de chiffres **en plus du token entier** :

```
SAN-LAB2000      -> ['san', 'lab2000', 'lab', '2000']
ONDULEURLAB300   -> ['onduleurlab300', 'onduleurlab', '300']
```

Le token entier est conserve : une recherche sur la forme collee reste exacte.
La regle s'applique aux documents **et** aux requetes, donc symetriquement.

### Tests de non-regression — `tests/test_phase2_ocr_lexical.py`

| Test | Ce qu'il verrouille |
|---|---|
| `test_ocr_and_native_forms_share_terms` | les deux formes partagent `lab` et `2000` |
| `test_glued_form_remains_searchable_as_is` | `lab2000` reste un terme |
| `test_distinct_models_do_not_collide` | `2000` et `2200` **ne se confondent pas** |
| `test_plain_words_are_untouched` | un mot sans chiffre ne gonfle pas l'index |
| `test_accents_are_still_folded` | `dégradé` == `degrade`, regle d'origine intacte |

**7 passed.** Suite complete : **192 passed, 21 deselected**, ruff propre.

Le troisieme test est le plus important : scinder les identifiants ne doit pas
rapprocher deux modeles voisins. `SAN-LAB 2000` et `SAN-LAB 2200` partagent
leur prefixe, et c'est le nombre qui les separe — exactement la distinction
que le corpus est construit pour exiger.

## 5. Le garde-fou de dimension renvoyait vers la commande qui detruit l'index

Premiere tentative de construction de l'index reel : **echec**, et l'exit code
`0` renvoye par le shell m'a d'abord fait croire le contraire — le code etait
celui du dernier maillon du tube (`| grep | tail`), pas celui de Python. Les
executions suivantes redirigent vers un fichier et relevent `$?`.

### Le refus initial, correct

```
ValueError: Collection maintidoc_text en 64 dimensions, modele en 1024.
Changer de modele impose une reindexation : relancer avec --recreate.
```

La collection sur disque etait l'index `--fake` (64 dimensions), BGE-M3 en
produit 1024. Le garde-fou a bien fonctionne : il a refuse de melanger les
dimensions plutot que de corrompre l'index.

### Mais `--recreate` corrompait l'index

```
ValueError: could not broadcast input array from shape (1024,) into shape (64,)
```

Diagnostic sur une copie :

| Verification | Resultat |
|---|---|
| `meta.json` apres `--recreate` | `maintidoc_text size=1024` ✅ |
| `collection/maintidoc_text/storage.sqlite` | **vecteurs a 64 toujours presents** ❌ |
| Reouverture de l'index | `inhomogeneous shape. The detected shape was (316,) + inhomogeneous part` |

En mode local, `delete_collection()` retire la collection de `meta.json` **sans
supprimer son `storage.sqlite`**. La collection renaissait donc avec des
metadonnees a 1024 et un stockage encore peuple de vecteurs a 64. Le
chargement suivant construisait un tableau a partir des deux, et **l'index ne
s'ouvrait plus du tout**.

Le defaut interessant n'est pas la fuite de stockage : c'est que **le message
d'erreur du garde-fou nommait la seule commande qui detruisait l'index qu'il
protegeait**. Un utilisateur qui suit l'instruction perd son index.

### Correctif

`_purge_local_collection()` supprime le repertoire de stockage **avant** que le
client n'ouvre la base — le seul moment possible : le client garde
`storage.sqlite` ouvert, et Windows ne supprime pas un fichier ouvert. Une
premiere version du test l'a appris de force, en tentant la purge apres un
`QdrantClient` dont le constructeur avait echoue : l'objet partiellement
construit detenait encore le handle.

Le purge ne concerne que le mode local (un vrai serveur Qdrant supprime bien
le stockage) et ne touche **que les espaces effectivement reconstruits** :
`--recreate --no-visual` ne doit pas jeter un index visuel qu'il ne remplacera
pas.

Verification du retablissement, en trois processus distincts :

```
1. etat corrompu     -> ECHEC : inhomogeneous shape
2. purge + 1024 dim  -> 1024 dim, 0 points ; upsert 1024d : 2 points
3. reouverture       -> OK, 2 points
```

### Tests — `tests/test_phase2_index_recreate.py`

| Test | Ce qu'il verrouille |
|---|---|
| `test_a_dimension_change_is_refused_without_recreate` | le garde-fou d'origine tient |
| `test_recreate_purges_the_storage_so_the_dimension_can_change` | **le defaut** |
| `test_the_index_reopens_after_a_dimension_change` | le symptome : index illisible |
| `test_purge_only_removes_the_collections_it_is_given` | l'index visuel survit |
| `test_purging_a_path_that_holds_nothing_is_harmless` | chemin neuf |

Verification que les tests attrapent le defaut, purge neutralisee :

```
FAILED test_recreate_purges_the_storage_so_the_dimension_can_change
FAILED test_the_index_reopens_after_a_dimension_change
2 failed, 3 passed
```

L'index corrompu a ete sauvegarde avant correction ; il ne contenait que
l'index factice et une reconstruction partielle, tous deux reproductibles.

## 6. Effet du reranker, mesure — resultat negatif

Ligne de base de la phase 6. La question de reference est celle du sujet :

> « Que signifie le voyant orange fixe sur le SAN-LAB 2000 ? »

Index reel : **342 points texte** (BGE-M3, 1024d) et **46 points visuels**
(CLIP, 512d) sur 41 documents, OCR inclus.

### Les deux configurations

| Rang | `--no-rerank` | avec reranker |
|---|---|---|
| 1 | SAN-R240-NOTE *(mauvais equipement)* | SAN-2000-NOTE |
| 2 | **SAN-2000-MANU OCR figure** | SAN-2200-NOTE *(mauvais)* |
| 3 | SAN-2000-NOTE | SAN-3000-NOTE *(mauvais)* |
| 4 | **SAN-2000-MANU p02_text_01** | SAN-R120-NOTE *(mauvais)* |
| 5 | SAN-2200-NOTE *(mauvais)* | SAN-R240-NOTE *(mauvais)* |
| 6 | SAN-3000-NOTE *(mauvais)* | OND-300-NOTE *(mauvaise famille)* |
| Latence fusion→preuves | **772 ms** | **43 867 ms** |

Le reranker **degrade** le resultat : il evince l'element OCR et le renvoi au
tableau, et remplit les six places par des « Note technique » quasi
identiques portant sur six equipements differents.

### Ce n'est pas un defaut de tri

Premiere hypothese : un tri inverse. Verification en scorant directement les
passages, le modele ayant par ailleurs donne 0,8085 contre 0,0004 sur une
paire propre. Le tri est correct ; le modele juge vraiment ainsi.

| Score | Element |
|---|---|
| 0,999866 | SAN-2000-NOTE — bon equipement, mais du remplissage |
| **0,996201** | SAN-2200-NOTE — **mauvais equipement**, presque le meme score |
| 0,724517 | OND-300-NOTE — **mauvaise famille** |
| 0,438859 | SAN-2000-MANU p02_text_01 — renvoi au tableau |
| **0,244958** | **SAN-2000-MANU p02_table_01 — la reponse** |

### La reponse attendue est un tableau

```
| Voyant | Etat | Signification | Action documentaire |
| orange | fixe | avertissement thermique sur le controleur A | verifier la ventilation ... |
```

Le cross-encoder la note **quatre fois plus bas** qu'une note portant sur le
mauvais equipement. Un modele entraine sur des paires question/reponse en
langue naturelle lit un tableau markdown delimite par des barres comme un
texte peu fluent, sans recouvrement avec la question, alors que les notes en
prose sont pleines de vocabulaire de forme interrogative.

### Le point le plus serieux

Le tableau **etait** candidat : BM25 le classe 17e des 20 qu'il verse a la
fusion. Il a donc atteint la fusion, puis **le reranking l'a sorti du dossier
de preuves**. Le composant ajoute pour ameliorer la precision est celui qui
perd la reponse.

Et **43,9 s de reranking a elles seules depassent le p95 < 30 s du §10**, avant
le moindre appel au VLM.

### Pourquoi c'est une bonne nouvelle pour la phase 6

Le corpus est construit pour exiger la discrimination de l'identifiant : les
huit premiers resultats BM25 sont des notes portant sur **huit equipements
differents**. La docstring de `rerank.py` annonce precisement cette fonction —
« laquelle de dix phrases quasi identiques parle de *ce* modele » — et la
mesure montre que le modele generique ne la remplit pas.

Le fine-tuning de la phase 6 (§5, 800 a 1500 triplets) a donc une **raison
mesuree** et non supposee, et deux cibles nommees : les tableaux, et la
discrimination des identifiants. La ligne de base contre laquelle le mesurer
est ici.

## 7. Quelle branche trouve reellement la reponse ?

Meme question, rang de l'element qui contient vraiment la reponse
(`SAN-2000-MANU:p2:p02_table_01`) dans chaque branche :

| Branche | Rang du tableau |
|---|---|
| Dense (BGE-M3, 1024d) | **hors du top 40** |
| Lexicale (BM25) | **17** — dans les 20 qu'elle verse a la fusion |
| Reranker | score 0,245 → **evince du dossier** |

**BM25 est la seule branche qui recupere la reponse.** C'est un resultat
inattendu et il justifie la conception hybride par sa composante la moins
couteuse : un systeme purement dense, comme la plupart des tutoriels RAG en
proposent, rendrait cette question **sans reponse** sur ce corpus.

Les cinq premiers resultats denses sont des notes portant sur cinq equipements
differents — le meme mode d'echec que les huit premiers de BM25. Les elements
OCR, eux, ressortent aux rangs 6, 7 et 10 en dense : le texte lu dans les
figures est bien represente.

## 8. Branche visuelle : question en francais → figure

Exigence du sujet. Trois questions en francais, rang de la figure attendue
parmi les 46 :

| Question | Figure attendue | Rang |
|---|---|---|
| « facade du SAN-LAB 2000 et position des voyants » | `SAN-2000-MANU:p02_fig_01` | **37 / 46** |
| « chemins redondants du SAN-LAB 2000 » | `SAN-2000-MANU:p02_fig_02` | **15 / 46** |
| « facade de l'onduleur ONDULEUR-LAB 300 » | `OND-300-MANU:p02_fig_01` | **18 / 46** |

Le hasard donnerait environ 23. **La branche visuelle fonctionne au niveau du
hasard**, alors meme que la premiere question reprend presque mot pour mot la
legende de la figure attendue : « FIG-01 : facade du SAN-LAB 2000 et position
des indicateurs ».

### La cause n'est pas le modele, c'est le corpus

Similarite cosinus entre paires de figures :

| Mesure | Visuel (CLIP) | Texte (BGE-M3) |
|---|---|---|
| moyenne | **0,7480** | 0,5473 |
| mediane | 0,7806 | — |
| paires > 0,95 | **26,7 %** | — |

Et le chiffre decisif : **17 vecteurs distincts pour 46 figures**.

```
1.0000  SAN-R240-PROC:p01_fig_01  ==  SAN-2000-PROC:p01_fig_01
1.0000  SAN-R240-PROC:p01_fig_01  ==  OND-300-PROC:p01_fig_01   <- autre famille
```

Dix documents partagent une figure « circuit documentaire » **identique au
pixel pres**, huit en partagent une autre. La legende distingue les
equipements, l'image non. Aucun encodeur d'images ne peut separer ce qui est
litteralement la meme image.

Pire : cette figure dupliquee est celle qui **domine le haut du classement
pour les trois questions**. Un vecteur generique partage par dix documents se
place au centre de l'espace et se retrouve donc proche de n'importe quelle
requete — un hub, au sens de la litterature sur la recherche vectorielle.

### Ce qui porte reellement l'information des figures

Deux choses, et aucune n'est l'encodeur d'images :

1. **la legende**, texte natif, indexee dans l'espace texte ;
2. **le texte OCR**, qui recupere l'identifiant *a l'interieur* de l'image —
   et qui, lui, differe bien d'un equipement a l'autre
   (`SAN-LAB2000 orange orange rouge` contre `ONDULEURLAB300 orange rouge`).

C'est la justification mesuree du travail OCR de la section 2 et de la
normalisation des identifiants de la section 4 : sur ce corpus, **l'OCR fait
le travail que la branche visuelle ne fait pas**.

### Verification faite avant de conclure

Un premier relevé semblait montrer des legendes incoherentes — une figure de
`SAN-2000-PROC` decrivant un « UPS-RACK 3000 ». C'etait un defaut de mon
script de mesure, qui indexait les elements par `element_id` seul alors que
`p01_fig_01` n'est pas unique entre documents : la derniere lecture ecrasait
les precedentes. Attribution corrigee, **les 46 legendes sont correctes et
distinctes**. Le corpus n'est pas en cause ; seule l'image l'est.
