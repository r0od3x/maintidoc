# Phase 7 — Deploiement et produit final

> Interface : `uv run streamlit run src/maintidoc/ui/app.py`
> Tests : `uv run pytest tests/test_phase7_ui.py` (+ `-m models` pour la vue)
> Fiche de limites : [`FICHE_LIMITES.md`](../FICHE_LIMITES.md)

Cette phase produit les livrables §13.1 (architecture et risques), §13.3
(prototype demontrable), §13.5 (fiche de limites) et §13.6 (demonstration).

---

## 1. L'interface

### 1.1 Logique et vue separees

Streamlit ne se teste pas sans navigateur. Tout ce qui **decide** vit donc dans
`src/maintidoc/ui/pipeline.py` — quelles branches sont disponibles, ce qui
manque et pourquoi, comment degrader — et `app.py` ne fait qu'afficher. Les
six tests de `tests/test_phase7_ui.py` portent sur la logique et tournent dans
la suite par defaut ; la vue est verifiee a part.

### 1.2 Deux modes, parce que le materiel l'impose

| Mode | Condition | Ce qui est rendu |
|---|---|---|
| `complet` | generation disponible | reponse redigee et citee |
| `recherche` | generation indisponible | **les preuves sourcees, non resumees** |

Le mode `recherche` n'est pas un repli degrade honteux : c'est la conduite
correcte face au defaut 11. Le 3B repond juste puis refuse de certifier ses
propres citations ; afficher son resume sans certification serait pire que de
n'en afficher aucun. L'interface rend alors les elements de preuve avec leurs
references, ce qui reste exploitable par un technicien.

Chaque absence porte son motif a l'ecran — « 43,9 s par requete et la bonne
reponse evincee (defaut 9) » plutot qu'une case decochee sans explication. Une
soutenance doit pouvoir repondre « pourquoi ? » sans aller lire un journal.

### 1.3 Les defauts mesures sont les defauts par defaut

Branche visuelle et reordonnanceur sont **decoches au demarrage**, et c'est un
choix fonde sur la mesure de la phase 6, pas une precaution : le
reordonnanceur est moins bon sur toutes les mesures de qualite et 87 fois plus
lent. Un test le verifie (`off["Reordonnanceur"] is False`), pour qu'un reglage
par defaut ne derive pas en silence.

### 1.4 La photo du §14.1

La branche visuelle n'acceptait qu'une **chaine de caracteres** : une photo
prise sur site n'avait aucun chemin jusqu'a l'index. `Retriever.retrieve`
accepte desormais `image: bytes | None` et encode la photo par
`encode_images`, et non par une paraphrase textuelle.

Trois tests couvrent le chemin, dont un qui verifie que la photo **ne
contourne pas** le controle d'acces. Le test a ete confronte au defaut : en
neutralisant la branche image, `test_a_photo_queries_the_visual_space_by_the_image`
echoue ; restaure, les six passent.

La capacite est reelle, son utilite est limitee par le defaut 8 : le corpus
n'a que 17 vecteurs distincts pour 46 figures. C'est le corpus qui est en
cause, pas le chemin de code.

---

## 2. Defaut 15 — un seul processus sur l'index local

Trouve en executant l'interface, pas en la lisant.

Un `curl` sur le serveur rendait **200** et la sonde de sante repondait `ok`.
Cela ne prouvait rien : Streamlit sert la coquille HTML par HTTP et n'execute
le script qu'a l'ouverture d'une session websocket. Il a fallu
`streamlit.testing.v1.AppTest`, qui execute reellement le script, pour voir :

```
RuntimeError: Storage folder ...\corpus\derived\qdrant is already accessed
by another instance of Qdrant client.
```

Qdrant en mode fichier pose un **verrou exclusif**. Deux onglets de
l'interface, ou une interface et une campagne d'evaluation en arriere-plan, et
le second echoue. C'est **dirimant pour une demonstration a plusieurs postes**
(§14), et l'application se contentait de planter.

Corrige en deux temps : `StoreBusy` traduit le verrou en message explicite, et
l'interface l'affiche en renvoyant a cette fiche. La cause, elle, demande le
mode serveur de Qdrant — donc la virtualisation materielle.

**Lecon de methode, la meme qu'en phase 2** : un code de retour n'est pas une
preuve d'execution. Le `exit code 0` de la phase 2 venait du shell ; le `200`
de la phase 7 venait du serveur HTTP. Dans les deux cas le programme n'avait
pas fait ce qu'on lui pretait.

---

## 3. Defaut 16 — le fichier d'echange s'epuise

En cherchant a reproduire les **3 erreurs sur 30** du bras avec
reordonnanceur :

```
OSError: Le fichier de pagination est insuffisant pour terminer
cette operation. (os error 1455)
```

Le fichier d'echange avait deja ete deplace sur le disque D en phase 0. Il
reste insuffisant quand le reordonnanceur et BGE-M3 coexistent.

Au passage, la campagne **comptait** ses erreurs sans les **nommer** : trois
echecs sur trente, c'est 10 % du bras, et il faut pouvoir dire lesquels. Le
rapport publie desormais `erreurs_detail`, comme il publiait deja les fuites
ACL par nom.

---

## 4. Le reordonnanceur, comparaison a l'identique

La phase 6 comparait 30 scenarios avec reordonnanceur a 150 sans : ce n'etait
pas une comparaison. Le bras de base a ete rejoue sur **les 30 memes**
scenarios.

| Mesure | Sans | Avec | Verdict |
|---|---|---|---|
| succes@5 | **0,933** | 0,833 | sans |
| Recall@5 | **0,528** | 0,378 | sans |
| Recall@20 | **0,783** | 0,633 | sans |
| nDCG@5 | **0,403** | 0,274 | sans |
| MRR@10 | **0,531** | 0,405 | sans |
| Latence p95 | **357 ms** | 31 093 ms | sans, **87x** |
| Erreurs | **0** | 3 | sans |

Le reordonnanceur generique est **moins bon sur toutes les mesures**, 87 fois
plus lent, et il introduit des erreurs la ou il n'y en avait aucune. Il reste
dans le code, desactivable, parce que le §3 le demande — mais il est decoche
par defaut et la raison est affichee.

---

## 5. Deploiement — ecrit, non verifie

| Fichier | Etat |
|---|---|
| `Dockerfile` | ecrit, **jamais construit** |
| `docker-compose.yml` | ecrit, **jamais lance** ; seule la syntaxe YAML est validee |

> **Correction prospective (phase 11).** Ce tableau dit « jamais construit » /
> « jamais lance ». Ce n'est plus vrai : la virtualisation a ete activee dans
> le BIOS et la composition tourne — cinq services demarres et interroges,
> image applicative de 3,67 Go. Voir
> [11_api_mlops.md](11_api_mlops.md).


**Cause unique** : la virtualisation materielle est desactivee dans le BIOS
(F10 → System Configuration → Virtualization Technology → Enabled). Docker
Desktop ne demarre pas.

Choix consignes dans la composition :

- **SeaweedFS a la place de MinIO.** La licence de MinIO a change en 2025 et
  son interface d'administration est passee derriere une offre commerciale.
  SeaweedFS expose la meme API S3, qui est ce dont le projet depend
  reellement.
- **Ollama reste hors composition.** Il sert le modele depuis l'hote, ou le
  GPU est accessible ; un conteneur sans passthrough GPU tournerait sur le
  processeur, et la phase 3 a mesure que c'est deja trop lent avec le GPU.
- **Aucun secret en clair.** Les mots de passe passent par
  `${VARIABLE:?message}`, qui refuse de demarrer si la variable manque.
- Le mode serveur de Qdrant y leve le defaut 15.

Ces fichiers sont livres comme **intention d'architecture verifiable**, pas
comme deploiement eprouve. Les annoncer autrement serait repeter la faute de
la phase 2.

---

## 6. Les sept points du §14

| # | Point | Etat |
|---|---|---|
| 1 | question accompagnee d'une photo | ✅ interface + `image=` dans le retriever |
| 2 | reponse citant une page et une figure | 🟡 **preuves** citees ; la redaction depend du defaut 11 |
| 3 | historique via MCP | ✅ en ligne de commande (phase 4) |
| 4 | preparer, approuver, creer un ticket | ✅ en ligne de commande (phase 4) |
| 5 | clarification face a une image ambigue | 🟡 le graphe l'atteint, la certification non |
| 6 | blocage d'un acces interdit et d'une injection | ✅ acces (etancheite 1,000) · 🟡 injection detectee, `neutralise()` non branche |
| 7 | performances, fine-tuning et limites | ✅ phase 6 + fiche de limites |

**Quatre points sur sept sont pleinement demontrables**, contre deux avant
cette phase. Les trois restants butent sur le meme obstacle : la generation.

---

## 7. Ce qui reste

| Element | Etat |
|---|---|
| Onglets MCP (historique, tickets) dans l'interface | non faits — la ligne de commande les couvre |
| `neutralise()` branche sur la construction du prompt | non fait |
| API FastAPI du §3 | extra `api` declare, non ecrite |
| MLflow exerce | non |
| Analyse de risques du §13.1 | la fiche de limites en tient lieu |
