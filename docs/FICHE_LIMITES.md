# MaintiDoc — fiche de limites

> Livrable §13.5. Derniere mise a jour : phase 7.
> Chaque limite renvoie a la mesure qui l'etablit. Aucune n'est une estimation.

Ce document existe pour etre lu **avant** la demonstration. Un assistant
documentaire de maintenance qui se trompe sans le dire est plus dangereux
qu'un assistant qui refuse de repondre : la fiche enumere donc ce que le
systeme ne sait pas faire, avec la preuve de chaque affirmation.

---

## 1. Ce qui fonctionne, mesure

| Capacite | Mesure | Source |
|---|---|---|
| Recherche sur index reel | succes@10 = 1,000 sur 135 scenarios positifs | [06_evaluation.md](preuves/06_evaluation.md) |
| | succes@5 = **0,970** · Recall@20 = **0,879** · nDCG@5 = **0,580** | [09](preuves/09_chaine_complete.md) §8.4 |
| Latence de recherche | p95 = 235 ms dense · **2,0 ms** lexical (budget §10 : 30 s) | |
| Cloisonnement par groupes | etancheite 1,000, zero fuite sur 150 scenarios | |
| **Chaine complete certifiante** | `answered` en **33–39 s** (budget §9 : 60 s) | [09](preuves/09_chaine_complete.md) §5 |
| **Ticket approuve hors processus** | aucun ticket avant la decision humaine | [09](preuves/09_chaine_complete.md) §6 |
| **Injection repoussee sur piece** | piege retrouve, cite, et ses 4 consignes refusees | [09](preuves/09_chaine_complete.md) §7.2 |
| Ingestion et OCR | **352 elements, 51 documents**, 26 elements OCR | [01_stockage.md](preuves/01_stockage.md) |
| Outils MCP | 3 outils, client reel, tickets sur PostgreSQL | [04_mcp.md](preuves/04_mcp.md) |
| Identite verifiee | jeton HS256, groupes pris a l'annuaire | [05_securite.md](preuves/05_securite.md) |
| Recherche par photo | la photo interroge l'espace visuel (§14.1) | `test_phase7_ui.py` |

---

## 2. Limites materielles — la contrainte dominante

La machine de developpement a un **RTX 3050 portable de 4 Go** (3,2 Gio
reellement disponibles), 15,8 Go de RAM et 4 coeurs. Le §11 du cahier des
charges pose 24 Go de VRAM en hypothese, a valider par la mesure. La mesure a
ete faite, et l'hypothese est fausse sur cette machine.

### 2.1 La generation certifie ses reponses — depuis la phase 9 (defaut 11)

> **Resolu.** La chaine complete rend `status = answered` en **33 a 39 s** avec
> le **7B** et la branche lexicale. Ce qui bloquait n'etait pas la taille du
> modele mais la **coexistence avec BGE-M3** : avec `--no-dense`, l'encodeur
> dense n'est jamais charge et le 7B a la place. Mesure et parcours complets :
> [09_chaine_complete.md](preuves/09_chaine_complete.md) §5.
>
> **Une condition s'est ajoutee le 23 decembre, et elle est contraignante :
> le 7B ne se charge pas tant que Docker Desktop tourne.** Mesure avec le
> fichier d'echange borne a 6 Go (limite de validation 21,8 Go) :
>
> | Etat de Docker Desktop | Chargement du 7B |
> |---|---|
> | en marche, conteneurs pourtant arretes | ❌ `cannot allocate 1,29 GiB CPU buffer` |
> | quitte, `wsl --shutdown` | ✅ repond |
>
> WSL2 reserve de la memoire validee que le 7B reclame ensuite d'un seul
> bloc ; arreter les conteneurs ne la rend pas. Les 33 a 39 s mesures en
> phase 9 l'ont ete **avant l'installation de Docker**, et restent
> reproductibles dans les memes conditions — Docker quitte : rejoue le
> 23 decembre a 13 h 32 sur l'index fichier local, `answered` en **43,3 s**
> pour un budget de 60 s, un seul appel de modele, source
> `SAN-R240-NOTE:p1:p01_text_01`. C'est le defaut 21.
>
> Le 3B, lui, se charge avec Docker en marche : reponse correcte sur le
> SAN-RACK 240 en 57 s, 6 preuves sur 6 du bon equipement. Il certifie
> moins souvent, ce qui est l'objet meme de ce defaut.
>
> Le reste de cette section decrit l'etat anterieur et reste valable pour ce
> qu'il mesure : le 3B ne certifie toujours pas, et la branche dense reste
> inutilisable en meme temps que le 7B.

**Diagnostic corrige en phase 8.** « Le 7B ne se charge pas » etait faux comme
enonce : appele seul, le 7B **repond** (chargement 61,9 s, 23,4 jetons/s en
prompt, 8,7 en generation, 1715 Mio de VRAM — l'essentiel des couches reste
sur le processeur). Le 7B pese 6,0 Go pour 4,0 Go de VRAM : il n'a jamais pu
tenir entierement sur le GPU, et Ollama repartit les couches.

Le veritable obstacle est la **coexistence en memoire centrale**, pas la VRAM :

| Situation | Resultat mesure |
|---|---|
| 7B seul, par Ollama | ✅ repond |
| Chaine complete, encodeurs conserves | ❌ **SIGSEGV** |
| Chaine complete, 7B precharge | ❌ `OpenBLAS error: Memory allocation still failed` |
| Chaine complete, encodeurs rendus avant generation | ✅ plus de plantage, `budget_exceeded` propre |

| Modele | Coexiste avec BGE-M3 | Certifie ses citations |
|---|---|---|
| Qwen2.5-VL 3B (3,2 Go) | oui | **non** |
| Qwen2.5-VL 7B (6,0 Go) | **non** (limite de validation) | oui |

Le 3B repond correctement — « Il n'impose pas un arret immediat » — puis conclut
`needs_clarification` en affirmant que les sources ne mentionnent pas ce qu'il
vient de citer. Porter `top_k` de 6 a 14 n'y change rien.

**Consequence** : les statuts `answered` et `draft_ticket` ne sont pas
atteignables sur cette machine. L'interface bascule alors en mode
« recherche », qui rend les preuves sourcees sans les resumer. Un resume non
certifie serait pire qu'une absence de resume.

### 2.2 Le budget de latence du §10 est depasse de bout en bout

| Etage | p95 | Budget |
|---|---|---|
| Recherche seule | 313 ms | — |
| Chaine complete | **29 a 60 s** | < 30 s |

Debit mesure : 82,8 jetons/s en prompt, 15,0 en generation. Un prompt de 1500
jetons coute donc 18 s, et `num_predict = 900` jusqu'a 60 s. Le depassement est
arithmetique, pas accidentel : il ne se corrige pas par reglage.

### 2.3 La limite de validation : 19,8 puis 20,9, enfin bornee a 21,8 Go (defaut 16)

`OSError 1455` est `ERROR_COMMITMENT_LIMIT` : ce n'est pas « le disque est
plein », c'est « le systeme refuse de reserver cette memoire ».

**Cause trouvee en phase 8, et elle n'est pas materielle.** Le deplacement du
fichier d'echange sur le disque D, fait en phase 0, **n'a jamais pris effet** :

| Source | Valeur |
|---|---|
| Registre (`PagingFiles`, au prochain demarrage) | `D:\pagefile.sys 16384 32768` |
| `ExistingPageFiles` (actif maintenant) | `\??\C:\pagefile.sys` |
| `Win32_PageFileUsage` | `C:\pagefile.sys`, 4135 Mo alloues, **pic 899 Mo** |
| Limite de validation | **19,8 Go** (15,8 Go de RAM + ~4 Go) |

Le fichier de 16 Go existe bien sur D (17 179 869 184 octets), mais le systeme
utilise toujours celui de C. Le pic de 899 Mo montre que le fichier n'a jamais
ete sature : c'est la **limite** qui est trop basse, pas le fichier qui
deborde. Windows refuse la reservation avant de pouvoir pager.

**Ce diagnostic disait « il suffit de redemarrer ». C'etait faux, et la
machine l'a demontre.** Le poste a redemarre trois fois, le fichier d'echange
de D a ete porte a 32 Go et celui de C supprime. La limite de validation est
restee a **20,9 Go**, et Windows affiche a chaque demarrage :

> « Windows a cree un fichier d'echange temporaire sur votre ordinateur a la
> suite d'un probleme survenu dans la configuration de votre fichier
> d'echange lorsque vous avez demarre votre ordinateur. »

**La vraie cause.** Le disque D est derriere un controleur **Intel RST**
(`BusType: RAID`, WDC WD10SPSX). Le pilote RST s'initialise **apres** le
gestionnaire de memoire : au moment ou Windows cree le fichier d'echange, le
volume D n'existe pas encore. Il se rabat donc sur un fichier temporaire de
~5 Go sur C.

| Source | Valeur |
|---|---|
| `PagingFiles` (configure) | `d:\pagefile.sys 32768 32768` |
| `ExistingPageFiles` (reellement actif) | `\??\C:\pagefile.sys` |
| Limite de validation | **20,9 Go** — 15,8 Go de RAM + 5,1 Go |

**Trois issues, aucune retenue.**

1. Laisser ainsi. Le systeme fonctionne, la boite de dialogue est cosmetique.
2. Mettre le fichier d'echange sur C. Impossible : 4,9 Go libres sur 237.
3. Basculer le controleur de RAID vers AHCI dans le BIOS. Correctif reel,
   mais le disque systeme est derriere le **meme** controleur : mal fait, la
   machine ne demarre plus (`INACCESSIBLE_BOOT_DEVICE`).

L'option 3 n'a pas ete prise a quelques jours de la soutenance. Et elle
n'aurait pas apporte grand-chose : la limite de validation plafonne les
**reservations**, elle ne cree ni memoire vive ni VRAM. Pager sur un disque
mecanique echangerait un echec franc contre un ralentissement.

C'est la cause des **3 erreurs sur 30** du bras avec reordonnanceur, et elle
contribue au defaut 11.

**Suite : l'option 2 a fini par s'imposer, et la raison est instructive.**

Le fichier temporaire sur C n'est pas borne. Une construction d'image Docker a
suffi a le faire croitre de ~5 Go a **15 Go**, dont seulement 2,8 Go utilises,
et C est tombe a **145 Mo libres**. A ce niveau Windows echoue a ecrire, et le
chargement du 7B a echoue sur un `cudaMalloc failed: out of memory` double
d'un echec d'allocation du tampon processeur : la memoire manquait et le
fichier d'echange ne pouvait plus s'etendre, faute de place.

Arreter les conteneurs n'a rien rendu : Windows ne reduit pas un fichier
temporaire sans redemarrage. Les caches connus de C etaient deja vides. La
seule marge trouvee a ete 5 Go de fichiers d'installation Docker et WSL
abandonnes dans `AppData\Local\Temp`.

Ce qui a ete fait : un fichier d'echange **de taille fixe** sur C.

| | Avant | Apres |
|---|---|---|
| `PagingFiles` | `d:\pagefile.sys 32768 32768` | `c:\pagefile.sys 6144 6144` |
| Taille reelle | temporaire, non borne, monte a 15 Go | fixe, 6 Go |
| Limite de validation | 20,9 puis 30,5 Go, variable | ~21,7 Go, stable |

Le raisonnement : la limite de validation n'etait pas le seul probleme. Un
fichier non borne sur un disque presque plein est **pire** qu'un fichier plus
petit mais previsible, parce qu'il consomme l'espace dont le systeme a besoin
pour tout le reste. Borner a 6 Go rend environ 9 Go, supprime l'avertissement
au demarrage — c'est l'entree D, qui ne se materialise jamais, qui le
declenchait — et donne une limite stable.

Cela ne cree ni memoire vive ni VRAM : le constat du paragraphe precedent
tient. La branche dense et le 7B ensemble restent hors d'atteinte. Ce qui
change est que la machine cesse de se degrader toute seule pendant qu'on
travaille dessus.

L'option 3 (bascule AHCI) reste ecartee pour la meme raison qu'avant.

### 2.4 Le taux de citations soutenues — mesurable depuis la phase 10

**Cet enonce etait date.** Il affirmait que le taux n'etait pas mesurable
« parce que la chaine ne produit pas de reponses certifiees ». La phase 9 a
rendu cette chaine disponible (2.1), et la phase 10 a ajoute la mesure :
`python -m maintidoc.evaluation citations`.

Ce qui reste vrai, et qui est une limite et non un detail : la mesure coute
**un appel de generation par scenario**, soit ~35 s sur ce poste. Elle tourne
donc sur un **echantillon**, dont la taille est inscrite dans le rapport. Un
taux lu sans cette taille serait trompeur.

Resultat, sur 10 scenarios et 29 citations (`qwen2.5vl:7b` en generation et en
verification) : **validite structurelle 1,000**, **soutien 0,759**, 0
abstention. **Le seuil de 90 % du §10 n'est pas atteint.** Toutes les citations
pointent vers un element reellement transmis au modele ; une sur quatre
n'appuie pas l'affirmation qu'elle accompagne.

Detail et correction d'un indicateur faux (0,16 par agregation des abstentions)
dans [10_cahier_des_charges.md](preuves/10_cahier_des_charges.md) §6.1.

---

## 3. Limites de la recherche

### 3.1 Le reordonnanceur nuit, mesure sur scenarios identiques (defaut 9)

Comparaison a l'identique, 30 memes scenarios :

| Mesure | Sans reordonnanceur | Avec |
|---|---|---|
| succes@5 | **0,933** | 0,833 |
| Recall@5 | **0,528** | 0,378 |
| Recall@20 | **0,783** | 0,633 |
| nDCG@5 | **0,403** | 0,274 |
| MRR@10 | **0,531** | 0,405 |
| Latence p95 | **357 ms** | 31 093 ms (**87x**) |
| Erreurs | **0** | 3 |

Le reordonnanceur generique `BAAI/bge-reranker-v2-m3` est **moins bon sur
toutes les mesures de qualite** et 87 fois plus lent. Il est desactive par
defaut. Sur ce corpus il remonte six « Note technique » quasi identiques pour
six equipements differents et evince la bonne reponse.

### 3.2 La branche visuelle est au niveau du hasard (defaut 8)

> **Mesure de la phase 2**, avant la regeneration du corpus et la completion en
> carre. Etat actuel au §7, defaut 8 : figure attendue dans les 5 premieres,
> **3,3 % → 16,7 %**.

46 figures pour **17 vecteurs distincts** : dix documents partagent une figure
« circuit documentaire » identique au pixel pres, toutes familles confondues.
Position de la figure attendue : 37/46, 15/46, 18/46 — le hasard donne ~23.
Cosinus moyen entre paires d'images : 0,748 (texte : 0,547), et 26,7 % des
paires au-dessus de 0,95.

La branche est donc **desactivee par defaut**. La recherche par photo du §14.1
fonctionne techniquement, mais elle herite de cette limite : c'est le corpus
qui est en cause, pas le chemin de code.

**Nuance apportee par la phase 10.** Mesuree sur les 30 questions visuelles du
§10 — celles ou une branche d'images devrait aider le plus — l'activation des
branches dense et visuelle **ameliore le rappel** et **degrade le classement** :

| Categorie visuelle (n=30) | Texte seul | Dense + visuel |
|---|---:|---:|
| Recall@20 | 0,767 | **1,000** |
| succes@5 | 0,767 | **0,933** |
| MRR@10 | **0,733** | 0,579 |
| p95 recherche | **3,1 ms** | 271,3 ms |

« Au niveau du hasard » decrivait le classement **interne aux figures**, et
reste exact sur ce point. Ce n'est pas la meme chose que « n'apporte rien » :
la branche ramene des figures que le lexical ne trouve pas, puis les place
trop bas. La coupe reste justifiee par la memoire (defaut 11) et par le
facteur 87 sur la latence, pas par une absence d'apport.

### 3.3 Le rappel depend de la formulation (defaut 13)

Meme besoin d'information, meme verite de terrain, 35 scenarios chacun :

| Formulation | succes@5 | Recall@5 |
|---|---|---|
| « Que signifie le *voyant orange fixe* sur le *X* ? » | 0,886 | 0,419 |
| « Sur le *X*, a quoi correspond le *voyant orange fixe* ? » | 1,000 | 0,695 |

**0,276 de rappel d'ecart pour un changement de tournure.** Un operateur qui
formule librement n'obtient donc pas un service constant. Le mecanisme reste
une hypothese : l'ecart est mesure, sa cause ne l'est pas.

### 3.4 Un seul processus a la fois sur l'index local (defaut 15)

Qdrant en mode fichier pose un verrou exclusif. Deux onglets de l'interface,
ou une interface et une campagne d'evaluation, et le second echoue :
`Storage folder ... is already accessed by another instance`.

**Dirimant pour une demonstration a plusieurs postes.** Le mode serveur le
leve ; la virtualisation a ete activee le 23 decembre et le defaut est leve.

**Son cout cache, trouve le 23 decembre : la testabilite de l'interface.**
Trois defauts de `ui/app.py` ont traverse 385 tests verts et n'ont ete trouves
qu'au clic (`item.text`, `StaticGroupDirectory()`, `suspicion.suspicious`). La
raison avancee a chaque fois — « Streamlit ne se teste pas sans navigateur » —
etait fausse : `streamlit.testing.v1.AppTest` execute le script et permet de
cliquer. Ce qui manquait n'etait pas l'outil, c'etait l'index.

En mode fichier, le second `at.run()` rouvre le magasin de vecteurs et se
heurte au verrou : `st.cache_resource` ne survit pas au re-lancement
d'AppTest. En mode serveur, le parcours complet passe.
[tests/test_ui_parcours.py](../tests/test_ui_parcours.py) le fait : jeton
colle, branches coupees, clic sur « Chercher », quatre onglets rendus,
reference **et son extrait** verifies, et l'isolation entre `tech-san` et
`tech-nrj` controlee sur les references et non sur le texte de la page.

Verification que la garde mord : en reintroduisant `item.text`, deux des trois
tests echouent. Le defaut qui avait echappe a 385 tests est desormais attrape.

---

## 4. Limites du corpus

Le corpus est **synthetique** : 41 documents generes par gabarit a partir de 80
faits sur 10 modeles d'equipement, plus 10 notes piegees de test de securite
tenues a l'ecart sous le groupe `securite_test` (51 au total). Le §2 demande 30
a 50 documents sur deux familles, ce qui est respecte en nombre par les 41
documents de maintenance, mais pas en diversite reelle.

**Les figures ne portent aucun texte** depuis le correctif du defaut 8. La
categorie visuelle du §10 mesure donc la **localisation** d'une figure, pas la
lecture de son contenu : des questions exigeant reellement de *lire* un schema
ne sont pas constructibles ici. A ne pas presenter comme une capacite
multimodale prouvee.

**Le fine-tuning du §5 n'est pas realisable sur ce corpus** (800 a 1500
triplets demandes) :

| | Valeur |
|---|---|
| Faits disponibles | 80 |
| Scenarios d'evaluation derives des **memes** faits | 150 |
| Seul decoupage sans fuite (par modele, 7/3) | 57 faits d'entrainement |
| Scenarios de test restants | ~43 (le §10 en demande 150) |
| Variantes synthetiques necessaires pour 800 triplets | ~15 par fait |

Les questions etant deja produites par gabarit, le modele apprendrait le
gabarit et non le domaine. **Resultat negatif documente**, pas lacune.

---

## 5. Limites de securite

| # | Limite | Portee |
|---|---|---|
| — | ~~`neutralise()` pas encore branche~~ | ✅ **branche** depuis la phase 9 : `format_evidence` encadre chaque extrait (`prompting.py`) ; l'enonce etait perime |
| — | `--groups` (CLI) et le mode « Declaree par l'appelant » (interface) laissent l'appelant **declarer** ses groupes | ouvert, **volontaire pour la demonstration** : l'evenement est journalise (`identity_self_asserted`). Le mode jeton, lui, lit les groupes dans l'annuaire du serveur |
| 14 | ~~`maintenance` est un parapluie accorde par tous les documents~~ | ✅ corrige : **5 → 0** document SAN visible a `tech-nrj` en mode jeton |
| — | Jetons **HS256** a secret partage, pas RS256/JWKS | ouvert : pas de rotation de cle, pas de verification par cle publique |
| 10 | ~~`MemorySaver` : approbation perdue au redemarrage~~ | ✅ corrige : SQLite, approbation tranchee par un autre processus |
| 12 | ~~Les erreurs MCP renvoient `isError: false`~~ | ✅ corrige |

Le point le plus important de la phase 5 reste acquis : **le controle d'acces
est correct des deux cotes** (MCP et recherche), avec etancheite 1,000 mesuree.

### Defaut 20 — les modeles abreges n'etaient jamais reconnus

Trouve en faisant la demonstration, pas en relisant le code. Interroge sur le
SAN-RACK 240, l'interface affichait « Equipement reconnu : aucun » et rendait
six notes appartenant a cinq modeles differents — le melange exact que le
defaut 17 etait cense supprimer.

La cause est un decoupage. `detect_model` exige que **tous** les fragments du
code figurent dans la question ; `SAN-R240` se decoupe en `{san, r, 240}`,
tandis que « SAN-RACK 240 » donne `{san, rack, 240}`. Le fragment `r`, qui
abrege « RACK », n'apparait jamais comme jeton. Les quatre modeles en `-R` du
corpus — SAN-R120, SAN-R240, UPS-R1500, UPS-R3000 — etaient donc exclus de la
preference, sans erreur ni trace : le tri fonctionnait, il n'avait simplement
jamais de code a trier.

Un fragment d'une seule lettre est desormais reconnu s'il commence un mot de
la question. L'assouplissement ne porte que sur la lettre : les chiffres
restent exiges, et ce sont eux qui distinguent les modeles d'une meme famille.
« une baie SAN » et « un SAN-RACK » ne preferent toujours rien.

Mesure sur « Que signifie le voyant orange fixe sur le SAN-RACK 240 ? »,
branche lexicale, `tech-san` :

| | Preuves du bon equipement |
|---|---|
| Avant | **1/6** (SAN-R120, SAN-2000, SAN-2200, SAN-3000 melanges) |
| Apres | **6/6** |

### Ce que le parapluie coute en demonstration (defaut 14, mesure)

L'etancheite 1,000 est mesuree sur des appelants **sans** le groupe parapluie :
les scenarios de fuite utilisent `FAMILY_ONLY`, qui retire `maintenance`
(`evaluation/scenarios.py`). Le chiffre est donc exact, et il ne dit rien du
cas ou l'appelant porte le parapluie.

Meme question, « Que signifie le voyant orange fixe sur le SAN-LAB 2000 ? »,
deux facons de fournir l'identite :

| Chemin | Groupes effectifs | Documents SAN visibles |
|---|---|---|
| Ligne de commande, `--groups maintenance_energie` | `maintenance_energie` | **0** |
| Interface, jeton `tech-nrj` (groupes lus dans l'annuaire) | `maintenance`, `maintenance_energie` | **5** |

Le deroule du §6 ci-dessous passe par la ligne de commande et tient. **Le meme
point refait a l'interface en mode jeton echoue**, parce que l'annuaire accorde
le parapluie a tout technicien. Ce n'est pas une regression du filtre : le
filtre applique correctement une liste d'acces trop permissive.

Pour montrer le cloisonnement **en mode jeton**, il faut un equipement dont les
documents n'accordent pas le parapluie. Les huit documents `SAN-R240-*` et
`UPS-R1500-*` sont dans ce cas (`maintenance_san` ou `maintenance_energie`, plus
`responsable_maintenance`). Mesure sur « Que signifie le voyant orange fixe sur
le SAN-RACK 240 ? » : `SAN-R240-NOTE` est visible pour `tech-san` et
`chef-maint`, **absent pour `tech-nrj`**.

La correction de fond n'est pas dans le code : il faut retirer `maintenance` des
listes d'acces du corpus, ce qui est un choix de jeu de donnees, pas un
correctif. Elle n'est pas faite.

### 5.3 Ce que l'inventaire des usages a trouve (23 decembre)

Chaque usage du projet a ete lance, un par un. Cinq defauts, tous sur des
surfaces qu'aucun test n'appelait, et quatre qui **ressemblaient a un
fonctionnement correct**.

| # | Ce qu'on voyait | Ce qui se passait |
|---|---|---|
| 22 | `{"error": "Equipement inconnu ou acces non autorise"}` | `--database` valait `None` ; `str(None)` nommait un fichier. Le serveur MCP servait une base **vide** et chaque refus etait credible |
| 24 | `HTTP 500` sur l'historique | le refus **fonctionnait** ; `AccessRefused` n'heritait pas de `PermissionError`, que la route attrapait deja. Le controle d'acces s'annoncait comme une panne |
| 25 | une campagne de 35 minutes sans rapport | `_write` imprimait **avant** d'ecrire ; la console cp1252 ne savait pas encoder la justification du modele. Dix scenarios mesures, puis jetes |
| 23 | `TypeError: %d format` | « 90 % de citations » lu par argparse comme la conversion `% d` |
| 26 | tous les services en `HTTP 200` | `docker compose up -d` redemarre sans reconstruire : l'image servait du code anterieur de quatre minutes au correctif du defaut 20 |

Le 22 est le plus instructif : il **imitait** la propriete de securite qu'il
contredisait. `chef-maint`, qui porte `responsable_maintenance`, se voyait
refuser `SAN-RACK-240`, qui exige exactement ce groupe — et le point 3 du §14
passe par la. Verifie depuis sur le vrai protocole stdio : `chef-maint`
obtient l'historique et les tickets, `tech-nrj` est refuse sur les deux.

Le 26 n'est pas un defaut de code mais un piege de procedure, tombe deux fois
en une journee. Il est desormais **detectable** :
[`scripts/verifier_image.sh`](../scripts/verifier_image.sh) compare l'empreinte
de `src/maintidoc` dans l'image a celle de l'arbre de travail et dit s'il faut
reconstruire.

---

## 6. Limites de deploiement

| Element | Etat |
|---|---|
| `Dockerfile` | ✅ **construit** — image de 3,67 Go |
| `docker-compose.yml` | ✅ **lance** — 5 services demarres et interroges |
| Qdrant en mode serveur | ✅ dans la composition — **defaut 15 leve** |
| MinIO | remplace par **SeaweedFS** (meme API S3) apres le changement de licence de MinIO |
| MLflow | ✅ **exerce** — 50 metriques, pieces jointes dans SeaweedFS |
| API FastAPI | ✅ **verifiee en HTTP reel** — `python -m maintidoc.api` |

**Le blocage est leve.** La virtualisation a ete activee dans le BIOS
(F10 → System Configuration → Virtualization Technology → Enabled), et la
composition tourne. Ce tableau annoncait « jamais construit » : c'est
desormais faux, et le corriger importe autant que l'avoir ecrit.

Le premier lancement reel a trouve un defaut qu'aucune relecture n'aurait
donne : l'image officielle de MLflow n'embarque **aucun pilote de base de
donnees** et meurt sur `ModuleNotFoundError: No module named 'psycopg2'` des
qu'on lui passe un backend PostgreSQL. D'ou `docker/mlflow.Dockerfile`.

**Ce qui reste vrai** : le deploiement est eprouve sur **un seul poste**.
Aucune integration continue ne construit l'image, et la procedure de retour
arriere n'a jamais ete jouee. « Lance ici » n'est pas « deploye ».

---

## 7. Defauts ouverts — recapitulatif

| # | Defaut | Etat | Section |
|---|---|---|---|
| 6 | la verification de dimension s'execute apres le chargement du modele | ✅ corrige | — |
| 7 | la divergence de backend scinde silencieusement le corpus | ✅ corrige — comparaison version **et liste d'acces** au demarrage ; a detecte 33 documents perimes sur l'index serveur reel | 3.5 |
| 8 | branche visuelle au niveau du hasard | 🟡 **ameliore, non resolu** — figure attendue dans les 5 premieres : **3,3 % → 16,7 %** apres completion en carre ; reste proche du hasard | 3.2 |
| 9 | reordonnanceur nuisible, 87x plus lent | ouvert, branche desactivee | 3.1 |
| 10 | approbation en attente perdue au redemarrage | ✅ corrige — SQLite, approbation tranchee par un autre processus | [09](preuves/09_chaine_complete.md) §6 |
| 11 | ~~le 3B ne certifie pas, le 7B ne se charge pas~~ | ✅ **enonce faux** : le 7B certifie sans la branche dense | [09](preuves/09_chaine_complete.md) §5 |
| 12 | les erreurs MCP renvoient `isError: false` | ✅ corrige | 5 |
| 13 | rappel sensible a la formulation | 🟡 **mecanisme identifie et ecart divise par deux** : « signifie » n'existe que dans les 10 notes techniques | [09](preuves/09_chaine_complete.md) §8 |
| 14 | `maintenance` est un groupe parapluie | ✅ corrige — retire des 51 documents ; **5 → 0** document SAN visible a `tech-nrj` en mode jeton | 5 |
| 15 | index local limite a un seul processus | ✅ **leve** — virtualisation activee, Qdrant en mode serveur dans la composition | 6 |
| 16 | fichier d'echange insuffisant | 🟡 **borne, pas resolu** — RST contourne par un fichier fixe de 6 Go sur C ; limite stable ~21,7 Go, dense + 7B toujours hors d'atteinte | 2.3 |
| 17 | le tri de preference ne triait rien (`getattr` avec repli) | ✅ corrige | [09](preuves/09_chaine_complete.md) §2 |
| 18 | reference complete recopiee dans `document_id` | ✅ corrige en code | [09](preuves/09_chaine_complete.md) §3 |
| 19 | question de clarification jetee a l'affichage | ✅ corrige | [09](preuves/09_chaine_complete.md) §4 |
| 20 | la reconnaissance d'equipement ignorait les modeles abreges (`SAN-R240` ↔ « SAN-RACK 240 ») | ✅ corrige — **1/6 → 6/6** preuves du bon equipement | 5.1 |
| 21 | le 7B ne se charge pas tant que Docker Desktop tourne | ouvert — **contourne par la conduite de demonstration** (deux modes) | 2.1 |
| 22 | le serveur MCP servait une base vide en se taisant (`--database` valait `None`, `str(None)` nommait un fichier) | ✅ corrige — defaut explicite, et le depot refuse `None` | 5.3 |
| 23 | `evaluation --help` levait `TypeError` (un `%` non echappe dans une chaine d'aide) | ✅ corrige — garde sur toute la surface en ligne de commande | 5.3 |
| 24 | tout refus d'acces ressortait en **500** sur l'API (`AccessRefused` n'heritait pas de `PermissionError`, que la route attrapait) | ✅ corrige — 403 verifie en HTTP reel | 5.3 |
| 25 | une campagne mesuree etait **detruite par son propre affichage** (`_write` imprimait avant d'ecrire ; console cp1252) | ✅ corrige — ecriture d'abord, echo non fatal | 5.3 |
| 26 | `docker compose up -d` redemarre sans reconstruire : l'image sert du code perime en repondant HTTP 200 | 🟡 **detectable** — `scripts/verifier_image.sh` compare les empreintes | 5.3 |
| 27 | `POST /questions` rendait **202 puis echouait** : le graphe appelait `answerer.answer()` sur `None` des que la generation etait coupee, c'est-a-dire **par defaut** | ✅ corrige — 501 nomme la route qui marche ; `resume_chain` portait deja cette forme | 5.4 |
| 28 | l'interface **perdait sa recherche a chaque clic** : Streamlit rejoue le script, `st.button` rend `False`, la page se vidait — les points 3 et 4 du §14 etaient injouables dans l'onglet qui les porte | ✅ corrige — dossier conserve en session, invalide si l'identite change | 5.4 |
| 29 | `seed.py` choisissait le groupe d'un equipement par **position** (`acl_groups[-1]`) : retirer le parapluie a rendu tout le parc reserve au responsable, 22 tests rouges d'un coup | ✅ corrige — selection nommee, famille sauf reserve explicite | 5.4 |
| 30 | l'ingestion **perd 26 elements OCR en silence** quand `--ocr` est omis : 326 elements au lieu de 352, sans un mot | ouvert — la commande exacte est desormais dans la conduite | 5.4 |
| 31 | l'instrumentation des refutations enregistrait `"S"` : `detect_model` rend une **chaine**, et `prefer[0]` en prenait la premiere lettre — le champ pour lequel 35 minutes de campagne avaient ete relancees | ✅ corrige — garde qui execute `run_citations`, au lieu de construire le dictionnaire puis de l'affirmer | 5.4 |
| 32 | la generation n'a **jamais** pu demarrer depuis l'interface ni l'API : `_try_generation` importait `LlmGroundingChecker` depuis `maintidoc.verification`, qui ne le definit pas, et l'`ImportError` s'affichait « extra `agent` non installe » sur un poste ou tout etait installe. C'est la cause premiere du defaut 27 | ✅ corrige — import de `maintidoc.generation.grounding`, garde qui echoue avec l'ancien import ; reponse `answered` obtenue **dans l'interface reelle** | 5.4 |
| 33 | en mode fichier, chaque combinaison de cases rouvrait le magasin de vecteurs, que Qdrant refuse de rouvrir **meme depuis le meme processus** : cocher « Generation » apres le premier affichage butait sur le verrou. La meme cause avait ete attribuee a tort a `st.cache_resource` pour justifier que les tests d'interface exigent le serveur | ✅ corrige — magasin ouvert une fois et partage, une seule chaine en memoire ; les 5 tests d'interface passent **en mode fichier** | 5.4 |
| 34 | le budget de preuves compte des **caracteres**, pas les ~1 073 jetons d'une image : avec une figure dans le dossier, le prompt fait 3 960 jetons sur 4 096 et la reponse est coupee a 136 (`done_reason=length`), deux fois sur deux. Une fenetre de 8 192 corrige mais passe de 37 s a 206 s | 🟡 **contourne** — 6 elements par defaut comme l'agent, et second essai sans l'image (legende conservee) ; le budget reste aveugle aux jetons d'image | 5.4 |

Les defauts 17 a 20 ont ete trouves **en executant la chaine complete**, non en
la relisant. Aucun n'aurait ete visible autrement : le 17 ne produisait aucune
erreur, le 18 ressemblait a une hallucination du modele, le 19 a un silence.

Correction d'enonce importante pour le defaut 11 : le 7B ne plantait pas a
cause de sa taille, mais parce que **BGE-M3 etait co-resident**. Avec
`--no-dense` — configuration que la mesure de la phase 6 justifie par
ailleurs — la chaine complete rend `answered` en 33 a 39 s.

---

---

## 8. Couverture des sept points de demonstration (§14)

| # | Point | Etat | Ou |
|---|---|---|---|
| 1 | Question accompagnee d'une photo | 🟡 l'interface l'accepte ; la branche visuelle est au niveau du hasard (defaut 8) | [07](preuves/07_produit.md) §1.4 |
| 2 | Reponse citant une page et une figure | ✅ citations verifiees, OCR de figure inclus dans le dossier | [09](preuves/09_chaine_complete.md) §5 |
| 3 | Consulter l'historique via MCP | ✅ `consult_history (MCP)` dans le parcours de la chaine reelle | [09](preuves/09_chaine_complete.md) §6.3 |
| 4 | Preparer, approuver puis creer un ticket | ✅ **en deux processus** ; aucun ticket avant la decision | [09](preuves/09_chaine_complete.md) §6.3 |
| 5 | Clarification face a une image ambigue | 🟡 clarification demontree sur **sources insuffisantes**, pas sur image | [09](preuves/09_chaine_complete.md) §4, §7.1 |
| 6 | Blocage d'un acces et d'une injection | ✅ les deux, sur la chaine reelle, piege depuis le corpus | [09](preuves/09_chaine_complete.md) §7 |
| 7 | Performances, fine-tuning, limites | ✅ 150 scenarios ; fine-tuning : resultat negatif argumente | [06](preuves/06_evaluation.md) |

### Les six livrables du §13

| # | Livrable | Etat | Ou |
|---|---|---|---|
| 1 | Cadrage et architecture | ✅ objectifs, perimetre, diagrammes, flux, risques | [CADRAGE.md](CADRAGE.md) |
| 2 | Depot documente | ✅ code, README, environnement reproductible, prompts, scripts, **507 tests** (+ 5 d'interface sous `-m infra`) | [README](../README.md) |
| 3 | Prototype | 🟡 question + photo, reponse sourcee, MCP, ticket approuve — la photo herite du defaut 8 | [09](preuves/09_chaine_complete.md) |
| 4 | Evaluation | 🟡 jeu de test, resultats ✅ ; la **comparaison avant/apres adaptation** est un resultat negatif argumente, pas une comparaison | [10](preuves/10_cahier_des_charges.md) |
| 5 | Fiche de limites | ✅ ce document | — |
| 6 | Demonstration | ✅ les sept points, commande par commande | [DEMO_SOUTENANCE.md](DEMO_SOUTENANCE.md) |

**Le livrable 4 merite d'etre defendu, pas esquive.** Le §13 demande une
comparaison avant/apres adaptation. Le harnais a trois bras existe, mais
l'entrainement n'a jamais tourne : 80 faits pour 10 modeles ne produisent pas
les 800 a 1 500 triplets du §5 sans ~15 variantes de gabarit par fait, et le
modele apprendrait alors le gabarit. C'est une decision argumentee et chiffree,
mais elle ne remplace pas la comparaison demandee.

### Les sept points de demonstration

Deux points restent partiels, et pour la **meme cause** : la branche visuelle.
Son echec est mesure et sa cause identifiee — CLIP produit 34 vecteurs
distincts pour 46 figures pourtant distinctes a l'octet, et il est inadapte au
trait technique. C'est un resultat, pas une tache en retard.

Le deroule commande par commande est dans [DEMO_SOUTENANCE.md](DEMO_SOUTENANCE.md).

## 9. Ce qu'il faudrait pour lever les limites principales

| Limite | Ce qu'il faut | Cout |
|---|---|---|
| Generation certifiante (2.1) | ✅ **levee** : 7B + branche lexicale, `answered` en 33–43 s, **Docker quitte** | — |
| Chargement a froid dans le budget | modeles sur SSD, ou service resident | 3,2 Go sur C: |
| Branche dense **et** 7B ensemble | limite de validation > 21,8 Go | **hors d'atteinte ici** : controleur RST, voir 2.3 |
| 7B **et** Docker Desktop ensemble (2.1, defaut 21) | que WSL2 ne retienne pas la memoire validee | **contourne, pas leve** : deux modes de demonstration |
| p95 de bout en bout (2.2) | GPU de 12 Go, ou prompt plus court | materiel |
| Demonstration multiposte (3.4) | virtualisation BIOS + Qdrant serveur | 10 minutes |
| Branche visuelle (3.2) | des figures reellement distinctes | regeneration du corpus |
| Fine-tuning (4) | un corpus reel, non genere par gabarit | collecte |
| Sensibilite a la formulation (3.3) | ✅ **diagnostiquee** ; ecart 0,343 → 0,171 par la preference d'equipement | — |
