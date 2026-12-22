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
