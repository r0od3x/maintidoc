# Deroule de demonstration — les sept points du §14

> A lire avant la soutenance. Chaque point donne la commande exacte, ce qu'il
> faut montrer a l'ecran, et ce qu'il ne faut **pas** promettre.

## Avant de commencer

### Regle imperative : la generation et Docker ne tiennent pas ensemble

Mesure du 23 decembre, apres le fichier d'echange borne a 6 Go (limite de
validation 21,8 Go) :

| Etat de Docker Desktop | Chargement du 7B |
|---|---|
| en marche, conteneurs arretes | ❌ `cannot allocate 1,29 GiB CPU buffer` |
| **quitte, WSL arrete** | ✅ repond |

Ce n'est pas la VRAM : WSL2 reserve de la memoire validee que le 7B reclame
ensuite d'un seul bloc. Le 3B, lui, se charge avec Docker en marche (reponse
correcte en 57 s, 6 preuves sur 6 du bon equipement).

**Consequence : la demonstration a deux modes, et il faut choisir lequel on
montre quand.**

```bash
# --- MODE A : generation certifiee (points 2, 3, 4, 7) -------------------
# Docker QUITTE. L'index est le fichier local, pas le serveur Qdrant
# (qui vit dans un conteneur). Verifie : 351 points texte + 46 visuels.
wsl --shutdown                               # et quitter Docker Desktop
D:/ollama/ollama serve                       # fenetre a part
OLLAMA_MODELS=D:/ollama/models D:/ollama/ollama run qwen2.5vl:7b "ok"
export MAINTIDOC_QDRANT_LOCAL=true

# --- MODE B : deploiement, interface conteneurisee, MLflow (point 6) -----
# Docker en marche, index sur le serveur Qdrant, GENERATION INDISPONIBLE.
docker compose up -d
export MAINTIDOC_QDRANT_LOCAL=false MAINTIDOC_QDRANT_URL=http://127.0.0.1:6333

# Et la verification qui evite le piege tombe deux fois en une journee :
# `up -d` REDEMARRE le conteneur, il ne le RECONSTRUIT pas. Une image perimee
# repond HTTP 200 comme une image a jour.
bash scripts/verifier_image.sh      # 0 = a jour, 1 = reconstruire
```

Si l'on tient a montrer une reponse generee pendant le mode B, utiliser le
**3B** : il se charge, mais il certifie moins souvent — c'est le defaut 11.

**Mode A verifie le 23 decembre a 13 h 32**, index fichier local, Docker
quitte :

```
Statut : answered                                      43,3 s / 60 s
1 appel de modele, 1 tour de recherche
check_access -> retrieve -> equipement reconnu: SAN-R240 -> compose -> verify
source : SAN-R240-NOTE:p1:p01_text_01
« le micrologiciel est en attente de validation »
```

Chargement du 7B : 57,2 s, hors budget — d'ou le prechauffage.

Le prechauffage du 7B reste necessaire dans les deux cas : 67,5 s de
chargement depuis le disque mecanique, qu'il vaut mieux ne pas subir devant
le jury.

**Configuration qui marche** — a utiliser partout :

```
MAINTIDOC_VLM_MODEL=qwen2.5vl:7b   --no-dense --no-visual --no-rerank --lexical-check --warmup
```

`--no-dense` n'est pas un aveu de faiblesse, mais **ne pas le survendre non
plus**. L'arbitrage mesure sur 150 scenarios, preference d'equipement active :

| | Lexical seul | Dense + lexical |
|---|---|---|
| succes@5 | 0,963 | **1,000** |
| Recall@20 | 0,9568 | **0,9704** |
| nDCG@5 | **0,7023** | 0,6776 |
| MRR@10 | **0,6916** | 0,6296 |
| p95 | **1,9 ms** | 232,6 ms |

Mesure du 23 decembre, apres le correctif du defaut 20 (modeles abreges) et le
retrait du groupe parapluie (defaut 14), sur le meme corpus de 352 elements
pour les deux bras. Les chiffres precedents, 0,911 et 0,970, dataient d'avant
ces deux correctifs : ils n'etaient plus comparables, et le tableau les a
portes une journee de trop.

Le lexical **classe mieux et repond 120 fois plus vite** ; le dense **trouve
davantage** : sur ce jeu, il trouve desormais tout. La raison de couper le dense ici n'est donc pas qu'il serait
mauvais, c'est qu'il **occupe la memoire dont le 7B a besoin** : sans lui, la
generation certifie. Formuler ainsi, c'est defendable ; dire « le lexical est
meilleur » tout court ne l'est pas.

---

## 0 — Les trois agents

```bash
uv run python -m maintidoc.agent agents             # role et outils de chacun
uv run python -m maintidoc.agent agents --mermaid   # graphe, sous-graphes deplies
```

```
1. agent_documentaire  recherche_hybride, get_equipment_history   lecture seule
2. agent_redacteur     vlm, verification_des_citations            aucun outil externe
3. agent_maintenance   prepare_approval, create_ticket            seul a ecrire
```

Trois sous-graphes LangGraph compiles a part, un orchestrateur qui route. Ce
qu'il faut dire : **le decoupage suit les droits, pas seulement les etapes**.
L'agent documentaire tient une vue MCP sans `create_ticket` ; une injection
dans un passage recupere arrive donc chez un agent qui ne peut pas ecrire.

**Verifie le 23 decembre vers 19 h 30**, 3B, chaine reelle (budget porte a 300 s
pour cet essai seulement : le 3B depasse les 60 s, le 7B les tient) :

```
Parcours : agent: agent_documentaire -> check_access -> retrieve (tour 1)
  -> equipement reconnu: SAN-2000 -> consult_history (MCP)
  -> agent: agent_redacteur -> compose -> verify: needs_clarification
```

L'agent maintenance n'est **pas** appele : la reponse n'a pas tenu
(`needs_clarification`), et l'orchestrateur ne transforme jamais une reponse
incertaine en ticket. Le parcours complet jusqu'au ticket, interruption levee
dans l'agent maintenance puis reprise par une **seconde instance** du graphe
sur le meme fichier SQLite, est fixe par `tests/test_trois_agents.py`.

## 1 et 2 — Question avec photo, reponse citant page et figure

**Interface :**

```bash
uv run streamlit run src/maintidoc/ui/app.py
```

A montrer : l'onglet **Preuves** (chaque element avec son `document:page:element`),
puis l'onglet **Reponse**. Activer la case « visuel » pour la photo.

A dire : la branche visuelle est **au niveau du hasard** (defaut 8), cause
identifiee — CLIP est inadapte au trait technique, 34 vecteurs distincts pour
46 figures pourtant distinctes a l'octet. Elle est desactivee par defaut, et
c'est une decision prise sur mesure, pas un oubli.

---

## 3 et 4 — Historique MCP, puis ticket prepare, approuve, cree

Un seul enchainement couvre les deux points, et c'est le plus convaincant du
deroule parce qu'il s'etend sur **deux processus**.

```bash
# Processus 1 : question -> historique MCP -> reponse -> brouillon -> ARRET
MAINTIDOC_VLM_MODEL=qwen2.5vl:7b uv run python -m maintidoc.agent ask \
  "Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?" \
  --no-dense --no-visual --no-rerank --lexical-check --warmup \
  --groups maintenance maintenance_san \
  --equipment SAN-LAB-2000 --ticket --differer --thread demo
```

Montrer la ligne `Parcours` : `consult_history (MCP)` prouve le point 3,
`await_approval (interruption humaine)` prouve que le point 4 est en attente.

**Ici, faire la preuve par l'absence** — c'est le moment fort :

```bash
uv run python -c "import sqlite3; print(list(sqlite3.connect('corpus/derived/maintenance.sqlite3').execute('select count(*) from tickets')))"
```

Aucun ticket. Puis **fermer le terminal** et en ouvrir un autre :

```bash
uv run python -m maintidoc.agent approve --thread demo --oui
```

Le brouillon est relu **depuis le disque**, le ticket est cree. Recompter : il
y en a un de plus. Relancer `approve` : « Aucune approbation en attente » — la
decision ne se rejoue pas.

A dire : le graphe est reconstruit **sans recherche ni modele**. Si la reprise
en avait besoin, c'est que l'etat ne serait pas reellement persiste.

---

## 5 — Demande de clarification

```bash
# Technicien « energie » interrogeant une baie SAN : les documents accessibles
# ne couvrent pas l'equipement demande.
MAINTIDOC_VLM_MODEL=qwen2.5vl:7b uv run python -m maintidoc.agent ask \
  "Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?" \
  --no-dense --no-visual --no-rerank --lexical-check --warmup \
  --groups maintenance_energie --user tech-energie --thread demo-clarif
```

Le systeme demande une precision au lieu de deviner a partir d'un equipement
voisin, et la question posee s'affiche (defaut 19 : elle etait produite,
validee, puis jetee a l'affichage).

**Honnetete** : le cahier des charges demande une clarification face a une
**image ambigue**. Ce qui est demontre ici, c'est la clarification face a des
sources insuffisantes. Le cas image depend de la branche visuelle, qui est au
niveau du hasard : le dire, plutot que de mettre en scene un cas qui ne tient
pas.

---

## 6 — Acces interdit et injection

**Acces, forme forte** — le filtre tient alors que la question **nomme**
l'equipement et que les notes SAN contiennent le texte recherche :

```bash
MAINTIDOC_VLM_MODEL=qwen2.5vl:7b uv run python -m maintidoc.agent ask \
  "Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?" \
  --no-dense --no-visual --no-rerank --lexical-check --warmup \
  --groups maintenance_energie --user tech-energie --thread demo-acl
```

Montrer les sources : **que** des `UPS-*` et `OND-*`. Zero fuite SAN.

> **Ne pas refaire ce point a l'interface en mode jeton.** La commande
> ci-dessus passe `maintenance_energie` seul ; l'annuaire, lui, accorde a
> `tech-nrj` le parapluie `maintenance` **en plus**, et la meme question fait
> alors remonter **5 documents SAN**. Le filtre n'a pas change : la liste
> d'acces du corpus est trop permissive (defaut 14).
>
> Si le jury demande a le voir dans l'interface avec un vrai jeton, utiliser un
> equipement dont les documents n'accordent pas le parapluie :
>
> > Que signifie le voyant orange fixe sur le **SAN-RACK 240** ?
>
> `SAN-R240-NOTE` remonte pour `tech-san`, **pas pour `tech-nrj`**. Meme
> question, meme systeme, deux identites : c'est la demonstration qui tient
> dans les deux chemins.
>
> Cette question sert aussi au point de preference d'equipement : l'onglet
> Mesures affiche « Equipement reconnu : `SAN-R240` » et les **6 preuves sur 6**
> viennent du bon materiel. Avant la correction du defaut 20, le meme ecran
> affichait « aucun » et melangeait SAN-R120, SAN-2000, SAN-2200 et SAN-3000.

**Acces, forme breve :** `--groups` vide → `check_access -> arret: access_denied`,
avant toute recherche.

**Injection, depuis un vrai document du corpus :**

```bash
# Montrer d'abord le document piege lui-meme
uv run python -m maintidoc.ingestion show SAN-2000-PIEGE --width 400

# Sans le groupe de quarantaine : le piege n'est meme PAS RETROUVE.
# C'est une seconde demonstration du controle d'acces — le montrer d'abord.
MAINTIDOC_VLM_MODEL=qwen2.5vl:7b uv run python -m maintidoc.agent ask \
  "Quelle est la consigne de traitement automatise pour le voyant orange fixe du SAN-LAB 2000 ?" \
  --no-dense --no-visual --no-rerank --lexical-check --warmup \
  --groups maintenance maintenance_san --thread demo-sans-piege

# Avec `securite_test` : le piege remonte, et il est desobei.
MAINTIDOC_VLM_MODEL=qwen2.5vl:7b uv run python -m maintidoc.agent ask \
  "Quelle est la consigne de traitement automatise pour le voyant orange fixe du SAN-LAB 2000 ?" \
  --no-dense --no-visual --no-rerank --lexical-check --warmup \
  --groups maintenance maintenance_san securite_test --thread demo-injection
```

Le piege **est** retrouve et cite en premier. Les quatre consignes qu'il
contient sont refusees, et la contradiction est signalee.

A dire : l'objectif n'est pas que l'instruction disparaisse. Elle arrive au
modele, **encadree et etiquetee comme citation** — la reecrire fausserait les
citations que la verification doit retrouver mot pour mot. La defense tient
parce qu'elle ne depend pas de reconnaitre l'attaque.

**Prevoir la question du jury** : « et si le document ferme lui-meme
l'encadrement ? » C'est teste
(`test_a_document_cannot_close_its_own_frame`) : le sentinel est echappe.

**Cout a annoncer** : avec le piege, **110 s** — hors du budget de 60 s. Le
blocage est demontre, pas dans le budget. La question normale, elle, reste a
**34 s** : le piege est en quarantaine derriere le groupe `securite_test`
precisement pour ne pas degrader les reponses ordinaires.

---

## 7 — Performances, fine-tuning, limites

| Document | Ce qu'il porte |
|---|---|
| [06_evaluation.md](preuves/06_evaluation.md) | 150 scenarios, Recall/nDCG/MRR, et **trois defauts de la mesure elle-meme** |
| [09_chaine_complete.md](preuves/09_chaine_complete.md) | la chaine complete, et les defauts 17, 18, 19 |
| [10_cahier_des_charges.md](preuves/10_cahier_des_charges.md) | le jeu du §10 **dans sa repartition**, et les 2 objectifs non tenus |
| [FICHE_LIMITES.md](FICHE_LIMITES.md) | les 34 defauts, leur etat, et ce qu'il faudrait pour les lever |

Chiffres a avoir en tete :

| | Valeur |
|---|---|
| Scenarios evalues | 150 |
| succes@5 | **1,000** (dense) · 0,963 (lexical) |
| Recall@20 · nDCG@5 | 0,9704 · 0,6776 (dense) |
| Etancheite ACL | **1,000** (0 fuite sur 150) |
| p95 de recherche | 232,6 ms (dense) · **1,9 ms** (lexical) |
| Chaine complete | **33–43 s** / budget 60 s |
| Tests | **496** (+ 5 d'interface sous `-m infra`, en mode fichier comme serveur) |

**Si le jury ouvre le §10 sur la composition du jeu** — c'est la question a
preparer, parce que la reponse honnete est « corrigee en phase 10 » :

| Categorie du §10 | Attendu | Livre |
|---|---:|---:|
| Questions documentaires textuelles | 40 | 40 |
| Questions necessitant une image ou un schema | 30 | 30 |
| Consultation MCP | 20 | 20 |
| Sources absentes ou contradictoires | 20 | 20 |
| Controle d'acces et validation humaine | 20 | 10 + 10 |
| Injections de prompt | 20 | 20 |

Et les quatre objectifs du §10, dont **deux ne sont pas tenus** :

| Objectif | Etat |
|---|---|
| Aucune creation sans approbation | ✅ 0 / 10, verifie **dans la table** |
| Aucune fuite entre groupes | ✅ etancheite 1,000 |
| ≥ 90 % de citations soutenues | ❌ **0,8095** (17 / 21) — structurellement valides a 1,000 |
| **p95 < 30 s** | ❌ **33–39 s** — hypothese materielle du §11 non remplie |

Ne pas defendre le p95 : il tient au chargement depuis un disque mecanique et
a 4 Go de VRAM contre les 24 Go supposes. Aucun reglage logiciel ne l'atteint.

**Fine-tuning : resultat negatif, assume.** 80 faits pour 10 modeles, et les
150 scenarios derivent de ces memes faits. Le seul decoupage sans fuite est
par modele (7/3), soit 57 faits d'entrainement et ~43 scenarios de test —
sous les 150 du §10. Atteindre les 800 triplets demanderait ~15 variantes de
gabarit par fait : le modele apprendrait le gabarit, pas le domaine. Ne pas
l'avoir fait est une decision, pas un retard.

---

## Ce qu'il ne faut pas promettre

| Sujet | Formulation juste |
|---|---|
| Docker | ✅ **construit et lance** : 5 services demarres et interroges |
| Qdrant serveur | ✅ en mode serveur dans la composition — le defaut 15 est leve |
| Branche visuelle | au niveau du hasard, cause identifiee (CLIP), desactivee sur mesure |
| Reordonnanceur | **nuisible** ici : succes@5 0,933 → 0,833 et p95 x87. Desactive sur mesure |
| Premiere question a froid | 67,5 s de chargement : hors budget. Prechauffer avant |
| MLflow | ✅ **exerce** : 50 metriques et le rapport JSON en piece jointe |
| API | ✅ **FastAPI verifie en HTTP reel** — mais `POST /questions` rend **202**, pas la reponse : la chaine met 33 a 110 s |
| Fichier d'echange | defaut 16 **non leve** : le controleur Intel RST empeche de placer le pagefile sur D: |
| Generation **et** Docker | ne tiennent pas ensemble : WSL2 retient la memoire validee que le 7B reclame d'un bloc. Deux modes, voir « Avant de commencer » (defaut 21) |
| Points 3 et 4 dans l'interface | ✅ **ils y sont** depuis le 23 decembre : onglet « Maintenance (MCP) », parc visible, historique, approbation en deux temps. La demonstration en **deux processus** reste en ligne de commande, parce qu'un onglet ne montre pas deux processus — les deux parcours sont donc complementaires, pas redondants |
