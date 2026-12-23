# MaintiDoc — Tableau de bord

Mis a jour : **2026-12-23** · Position : **les 7 phases du cahier des charges
sont couvertes**, plus quatre phases de consolidation (8 a 11) · Plan complet :
[docs/PLAN_ACHEVEMENT.md](docs/PLAN_ACHEVEMENT.md)

Legende : ✅ fait et **prouve par execution** · 🟡 code ecrit, pas encore
execute · ⬜ pas commence · 🔴 bloque par une cause externe

---

## Vue d'ensemble

> Deroule de demonstration, commande par commande :
> **[docs/CADRAGE.md](docs/CADRAGE.md)** · **[docs/DEMO_SOUTENANCE.md](docs/DEMO_SOUTENANCE.md)**

| # | Phase officielle | Etat | Preuve |
|---|---|---|---|
| 0 | Preparer la machine | ✅ **termine** | [00_machine.md](docs/preuves/00_machine.md) |
| 1 | Industrialiser le stockage vectoriel | ✅ **3 criteres sur 4** | [01_stockage.md](docs/preuves/01_stockage.md) |
| 2 | Ameliorer la recherche | ✅ **mesure, 3 resultats negatifs** | [02_recherche.md](docs/preuves/02_recherche.md) |
| 3 | Orchestration agentique | ✅ **chaine complete `answered`, 33–39 s** | [03_agent.md](docs/preuves/03_agent.md) · [09](docs/preuves/09_chaine_complete.md) |
| 4 | Connecter MCP | ✅ **client reel + PostgreSQL** | [04_mcp.md](docs/preuves/04_mcp.md) |
| 5 | Securite et gouvernance | ✅ **identite verifiee, audit** | [05_securite.md](docs/preuves/05_securite.md) |
| 6 | Evaluation et fine-tuning | 🟡 **recherche mesuree sur 150 scenarios ; fine-tuning : resultat negatif documente** | [06_evaluation.md](docs/preuves/06_evaluation.md) |
| 7 | Deploiement et produit final | ✅ **5 services en marche ; image construite et lancee** | [07_produit.md](docs/preuves/07_produit.md) |
| 8 | Murs materiels | 🟡 **plantages supprimes ; defaut 16 bloque par le controleur RST** | [08_murs_materiels.md](docs/preuves/08_murs_materiels.md) |
| 9 | Chaine complete de bout en bout | ✅ **`answered` en 33–39 s ; ticket approuve par un 2e processus** | [09_chaine_complete.md](docs/preuves/09_chaine_complete.md) |
| 10 | Jeu de test du §10, dans sa repartition | 🟡 **150 scenarios conformes ; 2 objectifs sur 4 tenus** | [10_cahier_des_charges.md](docs/preuves/10_cahier_des_charges.md) |
| 11 | API HTTP et suivi MLflow | ✅ **FastAPI verifie en HTTP reel ; 50 metriques dans MLflow** | [11_api_mlops.md](docs/preuves/11_api_mlops.md) |

---

## Phase 0 — Preparer la machine ✅

| Tache | Etat | Mesure |
|---|---|---|
| Fichier d'echange deplace sur D: | ✅ | `D:\pagefile.sys` 16–32 Go fixes |
| Hibernation desactivee | ✅ | 6,3 Go rendus |
| Environnement Python sur D: | ✅ | `D:\maintidoc\venv` |
| Ollama + modeles | ✅ | `qwen2.5vl:3b` et `:7b` sur D: |
| Tesseract + langue `fra` | ✅ | 5.4.0, `['eng','fra','osd']` |
| Test d'acceptation disque | ✅ | 7B : C: **stable a 8,1 Go** (avant : 0,09 Go) |
| Gain inattendu | ✅ | 7B **229,6 s → 162,9 s** ; tests 91 s → 38,7 s |

## Phase 1 — Stockage vectoriel ✅ 3/4

| Tache | Etat | Mesure |
|---|---|---|
| `MinioContentStore` + `PostgresMetadataStore` | ✅ ecrits | ruff propre |
| `CorpusStore` injectable | ✅ | 192 tests inchanges |
| `docker/compose.infra.yaml` | ✅ ecrit | volumes sur D: |
| Dependances non declarees corrigees | ✅ | survit a `uv sync` |
| **Ingestion vers PostgreSQL** | ✅ | **51 documents, 352 elements** |
| **Idempotence sur vrai serveur** | ✅ | **41/41 ignores** |
| **Persistance apres redemarrage** | ✅ | 41 / 317 intacts |
| **Filtre ACL servi par index GIN** | ✅ | `Bitmap Index Scan on elements_acl_idx` |
| **Persistance des index** | ✅ | 316 + 46 points sur **3 processus** |
| **Provenance complete** | ✅ | **0** element incomplet sur 317 |
| Tests infra | ✅ | **6 passed**, 3 ignores (MinIO) |
| Stockage objet S3 | 🔴 | **MinIO archive** — HTTP 410, 0 binaire |
| Qdrant en mode serveur | 🔴 | **Docker → virtualisation BIOS** |

> Defaut trouve par l'execution : ma cle etrangere imposait d'ecrire le
> document avant ses elements, ce qui detruisait la reprise sur incident
> (l'enregistrement est le marqueur de validation). Retiree. **Invisible en
> test unitaire.**

## Phase 2 — Ameliorer la recherche ✅

| Tache | Etat | Mesure |
|---|---|---|
| Recherche hybride dense + BM25 + visuelle | ✅ | 3 branches, fusion RRF |
| Tableaux extraits et dedupliques | ✅ | hors du corps de texte |
| Double verification des citations | ✅ | structurelle + semantique |
| **OCR execute pour de vrai** | ✅ | **317 → 343 elements**, 26 OCR, 28 s |
| OCR : identifiant lu dans la figure | ✅ | `SAN-LAB2000 orange orange rouge` |
| Coexistence BGE-M3 + reranker | ✅ | **3,36 Go** les deux charges, 3,28 Go libres |
| **Identifiants OCR normalises pour BM25** | ✅ | `SAN-LAB2000` partage `lab` + `2000`, **7 tests** |
| Index reel BGE-M3 (fini le `--fake`) | ✅ | **342 pts texte** (1024d) + 46 visuels, 274 s |
| **Effet du reranker, mesure** | ✅ | **degrade** : evince la reponse ; 772 ms → **43 867 ms** |
| Question en francais → bonne figure | ✅ | **echec mesure** : rangs 37/46, 15/46, 18/46 (hasard ≈ 23) |
| Cause de l'echec visuel identifiee | ✅ | **17 vecteurs distincts pour 46 figures**, 10 identiques au pixel |
| Quelle branche trouve la reponse | ✅ | **BM25 seule** ; dense hors top 40 |

## Phase 3 — Orchestration agentique 🟡 (bloquee par le materiel)

| Tache | Etat | Mesure |
|---|---|---|
| Graphe LangGraph complet | ✅ | 3 agents (sous-graphes) + orchestrateur, checkpointer |
| LangChain (§6) | ✅ | prompting, validation stricte, retriever — `langchain_bridge.py` |
| Execution avec un vrai VLM | ✅ | bout en bout, citation correcte |
| **Budget 60 s applique** | ✅ | verifie **apres** l'appel, transport borne au temps restant |
| **6 appels modele comptes** | ✅ | le verificateur de citations etait **non compte** |
| Budgets appliques au client, pas au noeud | ✅ | `agent/metering.py`, **15 tests** |
| **Arret sur budget, execution reelle** | ✅ | **60,387 s**, le correctif pris sur le fait |
| Sortie `needs_clarification` | ✅ | 34,77 s, reponse correcte et citee |
| Sortie `failed` (panne reelle) | ✅ | 13,05 s, arret propre et diagnostique |
| Branche MCP `consult_history` | ✅ | 29,30 s, 1 appel MCP |
| Sortie `answered` | ✅ **phase 9** | **7B + lexical : 33–39 s**, citation verifiee |
| Sortie `draft_ticket` + reprise | ✅ **phase 9** | ticket approuve **par un second processus** |

## Phase 4 — Connecter MCP ✅

| Tache | Etat | Mesure |
|---|---|---|
| 3 outils + jeton d'approbation | ✅ | teste hors ligne |
| **Point d'entree stdio du serveur** | ✅ | `python -m maintidoc.mcp_server` |
| **Serveur joint par un vrai client MCP** | ✅ | poignee de main, 3 outils, schemas |
| `user_id` absent des arguments | ✅ | verifie **a travers le protocole** |
| **Les 6 refus rejoues en direct** | ✅ | chacun son message propre |
| Jeton legitime : 1 ticket, rejeu idempotent | ✅ | `created=False`, meme ticket |
| **`--seed` idempotent** | 🔴 **defaut** | `UNIQUE constraint failed` |
| **Tickets sur PostgreSQL** | ✅ | PostgreSQL 16.10, **12 tests infra** |
| Index unique partiel sur PostgreSQL | ✅ | verifie dans `pg_indexes` |
| Journal d'audit, refus compris | ✅ | 12 lignes |

## Phase 5 — Securite ✅

| Tache | Etat | Mesure |
|---|---|---|
| **Identite verifiee (JWT)** | ✅ | le jeton authentifie, l'annuaire autorise |
| Revendication `groups` du jeton ignoree | ✅ | test dedie |
| `alg: none` et secret court refuses | ✅ | RFC 7518 §3.2, 32 octets |
| **Journal d'audit** | ✅ | JSON, sortie d'erreur, refus compris |
| Contenu et jetons interdits au journal | ✅ | `RedactionError` **appliquee** |
| Preuves journalisees par reference | ✅ | jamais d'extrait |
| **Injection, 3 canaux** | ✅ | detection + **neutralisation structurelle** |
| Neutralisation cablee dans le prompt | ⬜ | avant la phase 7 |
| `--groups` retire | ⬜ | trace et bruyant, mais present |

## Phases 6 a 7 ⬜

| Phase | Principaux manques |
|---|---|
| ~~5 — Securite~~ | ✅ **fait** — voir [05_securite.md](docs/preuves/05_securite.md) |
| 6 — Evaluation | 150 scenarios, Recall@5 / nDCG@5 / MRR@10, fine-tuning 3 bras |
| 7 — Produit | Docker, Streamlit, fiche de limites, soutenance |

---

## Bloquants pour toi

| # | Bloquant | Debloque | Action |
|---|---|---|---|
| 1 | Virtualisation desactivee dans le BIOS | Docker → Qdrant serveur, phase 7 | redemarrer → **F10** → System Configuration → Virtualization Technology → Enabled |
| 2 | MinIO archive en amont | stockage objet | choisir SeaweedFS ou Garage — **le code ne change pas** |

## Defauts ouverts

| # | Defaut | Ou | Phase |
|---|---|---|---|
| ~~1~~ | ~~Budget 60 s non applique~~ — **corrige** : verification apres l'appel + transport borne ([03_agent.md](docs/preuves/03_agent.md)) | `agent/metering.py` | 3 ✅ |
| ~~3~~ | ~~Identifiants OCR non normalises~~ — **corrige** : decoupage lettres/chiffres ([02_recherche.md](docs/preuves/02_recherche.md)) | `retrieval/lexical.py` | 2 ✅ |
| ~~2~~ | ~~`--seed` non idempotent~~ — **corrige** : existence verifiee sur `ticket_id`, **4 tests**. Premier correctif incomplet : la cle d'idempotence ne couvrait que les bases neuves | `mcp_server/seed.py` | 4 ✅ |
| 7 | **Corpus duplique entre backends** : ingerer vers PostgreSQL puis lire en JSON local donne un corpus perime d'apparence valide, sans avertissement. L'OCR avait ete perdu ainsi | `ingestion/backends.py` | 1 |
| 8 | **Branche visuelle au niveau du hasard** sur ce corpus (figures identiques). Decision a prendre : la conserver, la ponderer, ou documenter la limite | `retrieval/retriever.py` | 6 |
| ~~13~~ | ~~Identite declaree par l'appelant sur la chaine de recuperation~~ — **corrige** : jeton + annuaire serveur ([05_securite.md](docs/preuves/05_securite.md)) | `security/identity.py` | 5 ✅ |
| ~~14~~ | ~~Aucune journalisation dans `src/`~~ — **corrige** : journal JSON, metadonnees seules | `security/audit.py` | 5 ✅ |
| ~~12~~ | ~~Erreurs MCP hors protocole~~ — **corrige** : `CallToolResult(isError=...)` | `mcp_server/server.py` | 9 ✅ |
| ~~10~~ | ~~Point de reprise non durable~~ — **corrige** : SQLite, et `approve` tranche depuis un autre processus | `agent/checkpointing.py` | 9 ✅ |
| ~~11~~ | ~~Le 3B ne certifie pas ; le 7B ne se charge pas~~ — **enonce faux** : le 7B ne plantait qu'a cote de BGE-M3. Avec `--no-dense`, `answered` en 33–39 s | mesure, phase 9 | 9 ✅ |
| 9 | **Reranker generique nuit** a la precision et coute 43,9 s (> p95 30 s du §10). Cible du fine-tuning phase 6 | `retrieval/rerank.py` | 6 |
| 4 | Comptage modele **faux** — le verificateur de citations appelait le modele par citation sans etre compte. **Corrige** au client | `agent/metering.py` | 3 ✅ |
| ~~5~~ | ~~`--recreate` corrompait l'index~~ — `delete_collection()` laissait `storage.sqlite` en mode local ; le message du garde-fou **renvoyait vers la commande qui detruisait l'index**. **Corrige** : purge avant ouverture, **5 tests** | `retrieval/store.py` | 2 ✅ |
| ~~6~~ | ~~Controle de dimension apres le chargement du modele~~ — **corrige** : le journal est compare avant de charger quoi que ce soit | `retrieval/cli.py` | 9 ✅ |

## Etat permanent

```
507 passed, 41 deselected   ·   5 d’interface sous -m infra   ·   ruff : propre
Interface de bout en bout : `pytest tests/test_ui_parcours.py -m infra` (fichier ou serveur)
Composition Docker : qdrant 6333, postgres 5432, seaweedfs 8333, mlflow 5000, app 8501
Index : 351 points texte + 46 visuels, en fichier local ET sur le serveur Qdrant
Ollama sur 127.0.0.1:11434 — qwen2.5vl:3b par defaut (.env), 7B pour la demonstration
Attention : le 7B ne se charge pas tant que Docker tourne (defaut 21, deux modes
de demonstration dans DEMO_SOUTENANCE.md)
```
