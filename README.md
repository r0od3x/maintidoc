# MaintiDoc

Assistant documentaire **multimodal et agentique** pour la maintenance SAN.

Un technicien pose une question en français, éventuellement avec une photo.
MaintiDoc répond à partir de la documentation autorisée, **cite les pages et
figures réellement récupérées**, consulte l'historique d'interventions via MCP
et peut préparer un ticket — dont la création exige une **approbation humaine
explicite**.

> Aide documentaire uniquement. MaintiDoc ne pilote aucun équipement, ne
> garantit aucun diagnostic et ne remplace ni les procédures de sécurité ni un
> technicien habilité. Le corpus de démonstration est **fictif**.

Cahier des charges : [`docs/cahier_des_charges.pdf`](docs/cahier_des_charges.pdf) ·
Feuille de route : [`docs/ROADMAP.md`](docs/ROADMAP.md)

## État : les 7 phases du cahier des charges sont couvertes

La chaîne complète fonctionne de bout en bout sur cette machine : une question
en français, la récupération, une réponse **certifiée** avec ses citations
vérifiées, l'historique consulté via MCP, puis un ticket **approuvé par un
second processus** — le tout en 33 à 39 s pour un budget de 60 s.

Le projet suit les 7 phases officielles du cahier des charges. La numérotation
interne du dépôt (10 jalons) est conservée dans
[`TODO.md`](TODO.md) ; la correspondance y est donnée.

| Phase officielle | Objet | État |
|---|---|---|
| 1 | Industrialiser le stockage vectoriel | **fait** — 3 critères sur 4 |
| 2 | Améliorer la recherche | **fait** — mesuré, 3 résultats négatifs documentés |
| 3 | Orchestration agentique | **fait** — `answered` en 33–39 s |
| 4 | Connecter MCP | **fait** — client réel, PostgreSQL |
| 5 | Sécurité et gouvernance | **fait** — identité vérifiée, audit, injection |
| 6 | Évaluation et fine-tuning | **partiel** — 150 scénarios **dans la répartition du §10** (corrigée en phase 10) ; 2 objectifs sur 4 tenus ; fine-tuning : résultat négatif argumenté |
| 7 | Déploiement et produit final | **fait** — interface réelle, **API FastAPI**, **suivi MLflow**, composition Docker **construite et lancée** (5 services) |

Chiffres mesurés, pas estimés :

| | Valeur |
|---|---|
| Scénarios évalués | **150** |
| succès@5 / succès@10 | **0,970 / 1,000** (dense + lexical + préférence) |
| Étanchéité ACL | **1,000** — 0 fuite |
| p95 de recherche | **2,0 ms** (lexical) · 235 ms (dense) |
| Chaîne complète | **33–39 s** / budget 60 s |
| Tests | **346** hors modèles |

### Ce qui reste, et pourquoi

Trois limites tiennent au **matériel de cette machine** (4 Go de VRAM, limite de
validation 21,8 Go, modèles sur disque mécanique) :

- la branche **dense** et le modèle 7B ne tiennent pas ensemble — la
  configuration retenue est lexicale, ce que la mesure justifie par ailleurs ;
- une **première question à froid** coûte 67,5 s de chargement, hors budget ;
- le **7B et Docker Desktop** ne tiennent pas ensemble non plus : WSL2 réserve
  de la mémoire validée que le 7B réclame ensuite d'un seul bloc. La
  démonstration a donc deux modes, décrits dans
  [`docs/DEMO_SOUTENANCE.md`](docs/DEMO_SOUTENANCE.md) (défaut 21).

Les deux limites qui tenaient à la **virtualisation désactivée au BIOS** sont
levées : elle a été activée le 23 décembre, l'image Docker est construite, les
cinq services tournent, et Qdrant en mode serveur accepte plusieurs processus
simultanés — ce que l'index fichier refusait.

Une tient à un **résultat négatif assumé** : la branche visuelle est au niveau
du hasard, parce que CLIP produit 34 vecteurs distincts pour 46 figures
pourtant distinctes à l'octet. Elle est désactivée par défaut.

Tout cela est mesuré et chiffré dans
[`docs/FICHE_LIMITES.md`](docs/FICHE_LIMITES.md) — 19 défauts, leur état, et ce
qu'il faudrait pour lever chacun. Le déroulé de démonstration commande par
commande est dans
[`docs/DEMO_SOUTENANCE.md`](docs/DEMO_SOUTENANCE.md).

Les objectifs, le périmètre, l'architecture réelle, les flux de données et les
risques sont dans [`docs/CADRAGE.md`](docs/CADRAGE.md) — qui dit aussi en quoi
le système livré **diffère** des diagrammes de cadrage initiaux, et pourquoi.

## Démarrage

```bash
uv sync --group dev          # environnement reproductible (uv.lock)
uv run pytest -q             # 507 tests hors modèles et infra, ~40 s
uv run ruff check .
cp .env.example .env         # puis renseigner les valeurs locales
```

Les tests qui chargent de vrais modeles sont marques `models` et **exclus par
defaut**. Ils se lancent un module a la fois :

```bash
uv run pytest -m models tests/test_retrieval_models.py   # 8 tests
uv run pytest -m models tests/test_phase4_models.py      # 4 tests
```

Les reunir dans un meme processus epuise la memoire (voir plus bas).

Aucun service externe n'est requis : contrats, configuration, prompts et
ingestion sont testables hors ligne.

### Corpus

Le corpus compte **51 documents sur deux familles d'equipement** (baies SAN et
onduleurs), soit **352 elements** indexables (351 points texte, 46 visuels).
Dix de ces documents sont des **notes piegees** maintenues en quarantaine sous
le groupe `securite_test`, pour la campagne d'injection du §10 :

| Source | Documents | Contenu |
|---|---|---|
| `corpus/raw/san_lab_2000/` | 1 | Manuel SAN-LAB 2000 d'origine, 9 pages |
| `corpus/raw/genere/` | 40 | Manuels, fiches d'alarmes, procédures et notes, générés |
| `corpus/raw/redteam/` | 1 | Note **piégée** : une instruction glissée dans un document, pour la démonstration du §14.6 |

Les 40 documents générés couvrent 10 modèles fictifs. Leurs tableaux
d'indicateurs sont **volontairement divergents** : le *voyant orange fixe*
existe sur les 10 modèles et y signifie 10 choses différentes. Répondre
correctement impose donc d'identifier le modèle d'abord — c'est le négatif
difficile que le cahier des charges demande d'apprendre au reranker (§5).

```bash
uv run python -m maintidoc.synth generate     # deterministe, graine fixe
```

La génération est reproductible à l'octet près : regénérer puis réingérer ne
produit aucun travail. Elle écrit aussi `eval/datasets/corpus_facts.json`, qui
enregistre pour chaque fait la page où il a été écrit — la vérité de terrain
de la phase 9 vient du générateur, pas d'une annotation manuelle de 40
documents.

### Ingestion du corpus

```bash
uv sync --extra ingestion
# `--ocr` n'est pas optionnel en pratique : sans lui l'ingestion rend
# 326 elements au lieu de 352 — les 26 textes lus sur les figures manquent,
# et rien ne le signale (defaut 30). Toujours l'utiliser.
uv run python -m maintidoc.ingestion ingest --ocr \
  --tesseract "C:/chemin/vers/tesseract.exe"
uv run python -m maintidoc.ingestion stats           # doit afficher 352
uv run python -m maintidoc.ingestion stats
uv run python -m maintidoc.ingestion show SAN-MAN-001 --page 2
```

Les sorties vont dans `corpus/derived/` (ignoré par Git, entièrement
reconstructible). Relancer `ingest` sur un corpus inchangé ne fait rien : la
clé est le SHA-256 des octets source. Les identifiants d'élément restent
stables d'une exécution à l'autre, sans quoi toute citation déjà enregistrée
dans une évaluation deviendrait fausse.

## Structure

```
src/maintidoc/
  contracts/      modèles Pydantic partagés (voir ci-dessous)
  config.py       configuration et secrets, lus dans l'environnement
  prompts.py      chargement des prompts versionnés + empreinte SHA-256
  verification.py contrôle structurel des citations
  versions.py     empreinte de version d'une exécution
  ingestion/      phase 2 : manifeste, extraction, stockage, idempotence
  synth/          générateur de corpus synthétique (outil de développement)
  retrieval/      phases 3-4 : embeddings, Qdrant, BM25, fusion RRF, reranker
  generation/     phase 5 : appel VLM, vérification structurelle et sémantique
  mcp_server/     phase 6 : outils MCP, approbation, idempotence, audit
  agent/          trois agents LangGraph (agents.py), orchestrateur (graph.py), budgets, interruption humaine
prompts/          answer_v1.yaml, visual_analysis_v1.yaml,
                  evidence_check_v1.yaml, ticket_draft_v1.yaml
corpus/raw/       documents sources (manuel SAN-LAB 2000)
notebooks/        prototype d'origine, conservé comme référence
legacy/           application Streamlit du prototype, gelée
docs/             cahier des charges, feuille de route, schémas
```

## Les contrats

Tout transite par des modèles Pydantic, importables depuis
`maintidoc.contracts` :

| Modèle | Rôle |
|---|---|
| `Element` | unité indexée du corpus, avec provenance et `acl_groups` |
| `ElementRef` | identité citable : `document_id:pN:element_id` |
| `Evidence` / `EvidenceBundle` | ce qui a été récupéré **et transmis** au modèle |
| `AnswerV1` | réponse structurée (§7 du cahier des charges) |
| `TicketDraft` / `ApprovalToken` | action sensible liée à un utilisateur et à un contenu exact |
| `RunVersions` | modèle, prompts, reranker, index et corpus d'une exécution |

`Element.extraction` (ajouté en phase 2) distingue trois provenances :
`native` (couche texte ou image incorporée), `ocr` (texte reconnu) et `render`
(zone rendue pour une figure vectorielle). Du texte issu d'OCR n'a pas la même
fiabilité qu'une couche texte, et l'évaluation doit pouvoir les séparer.

`AnswerV1` remplace le schéma JSON écrit à la main dans le notebook. Le même
objet contraint la génération, valide la sortie et sert de corps de réponse à
l'API :

```python
from maintidoc.contracts import AnswerV1, answer_json_schema

result = client.chat(model=..., messages=..., format=answer_json_schema())
answer = AnswerV1.model_validate_json(result.message.content)
```

Trois règles sont imposées par le code, parce qu'un prompt ne peut pas les
garantir :

- `answered` sans citation → rejeté ;
- `needs_clarification` sans question de clarification → rejeté ;
- action proposée sur une réponse non étayée → rejeté.

## Vérification des citations

`maintidoc.verification.verify_structural` établit qu'une citation désigne un
élément **réellement récupéré et transmis**. Cela écarte les références
inventées.

Cela ne démontre **pas** que le passage cité soutient l'affirmation. L'objectif
de 90 % de citations soutenues est une propriété sémantique, vérifiée en
phase 5 (`prompts/evidence_check_v1.yaml`). Une réponse ne doit jamais être
présentée comme « sourcée » sur la seule foi du contrôle structurel.

## Décisions figées en phase 1

- **Base vectorielle : Qdrant.** Le cahier des charges indique Qdrant, un schéma
  du prototype indiquait PGVector. Qdrant est retenu, notamment pour le
  filtrage par `acl_groups` dans la charge utile.
- **Modèle vision-langage : `qwen2.5vl:7b` par défaut.** Le prototype
  référençait `qwen3.8:27b`, qui n'est pas un tag Ollama réel et n'est pas
  multimodal : les images jointes n'étaient pas vues par le modèle. Vérifier le
  tag disponible avec `ollama list`.
- **Encodeur visuel multilingue** (`jina-clip-v2`), afin qu'une question en
  français interroge directement les images. Le CLIP ViT-B/32 du prototype
  obligeait le technicien à saisir une requête en anglais.
- **Secrets exclusivement dans l'environnement**, jamais dans Git, les prompts
  ou les journaux (`SecretStr`, `.env` ignoré par Git).

### Indexation

```bash
uv sync --extra retrieval
uv run python -m maintidoc.retrieval build              # modèles réels
uv run python -m maintidoc.retrieval build --fake       # hors ligne, plomberie seule
uv run python -m maintidoc.retrieval stats
uv run python -m maintidoc.retrieval search "voyant orange sur le SAN-LAB 2000"
uv run python -m maintidoc.retrieval search "chemins redondants" --space visual
uv run python -m maintidoc.retrieval search "voyant orange" --groups maintenance_energie
```

Deux collections Qdrant, parce que les deux espaces n'ont ni la même dimension
ni le même modèle :

| Collection | Contenu | Modèle |
|---|---|---|
| `maintidoc_text` | texte, tableaux, **légendes de figures** | BGE-M3 |
| `maintidoc_visual` | figures et illustrations | CLIP ViT-B/32 + tour texte multilingue |

Une figure légendée est indexée **dans les deux** sous la même référence : elle
se trouve par sa légende comme par son contenu, et la fusion de la phase 4 les
réunit au lieu de compter la figure deux fois.

**Qdrant tourne en mode local** — même moteur, même API, sans serveur ni
Docker. L'URL d'un serveur reste utilisable (`--qdrant-url`) et sera la
configuration de la phase 10.

#### Choix de modèles et licences

| Rôle | Modèle | Licence |
|---|---|---|
| Texte | `BAAI/bge-m3` | MIT |
| Image | `sentence-transformers/clip-ViT-B-32` | Apache-2.0 |
| Requête visuelle | `sentence-transformers/clip-ViT-B-32-multilingual-v1` | Apache-2.0 |

La tour texte multilingue est alignée sur l'espace image de CLIP : **une
question en français interroge directement l'index visuel**. Le prototype
imposait une seconde zone de saisie en anglais, la tour texte de CLIP ViT-B/32
étant anglophone.

`jinaai/jina-clip-v2` obtient de meilleurs scores et tient dans un seul modèle,
mais sa licence CC-BY-NC-4.0 interdit l'usage commercial : retenu comme option,
pas comme défaut, la revue de licences du cahier des charges (§3) devant
trancher.

#### Résultats mesurés

Index réel : **316 points texte** (BGE-M3, 1024d) et **46 points visuels**
(CLIP, 512d) sur 41 documents, construits en 302 s sur CPU.

> Chiffres de la phase d'indexation. Après la régénération des figures et
> l'ajout des dix documents piégés, l'index courant compte **351 points texte**
> et **46 visuels** sur **51 documents**, reconstruits en 307,8 s.

Ce qui fonctionne :

- une question française retrouve la bonne figure **par sa légende**, dans
  l'index texte, sans aucune ressaisie en anglais ;
- « Que signifie le voyant orange fixe sur le SAN-LAB 2000 ? » place un
  document SAN-LAB 2000 en **premier**, devant les neuf autres modèles qui
  emploient la même formule — la discrimination par modèle fonctionne ;
- une requête française et sa traduction anglaise sont alignées
  (cosinus 0,85 à 0,99).

#### Limite mesurée : discrimination du français dans l'index visuel

`clip-ViT-B-32-multilingual-v1` projette le français dans un cône étroit. Deux
requêtes françaises **sans rapport** obtiennent un cosinus de **0,977**, là où
la paire anglaise équivalente est à **0,787**. L'alignement entre langues est
correct ; c'est la séparation *à l'intérieur* du français qui est mauvaise.

Conséquence : interrogé seul, l'index visuel classe les requêtes françaises de
façon presque identique quelle que soit la question. En pratique les figures
sont atteintes par leurs légendes dans l'index texte, que BGE-M3 traite bien.

Trois suites possibles, à trancher :

1. accepter la limite — les légendes portent déjà la recherche de figures ;
2. passer à `jinaai/jina-clip-v2`, nettement meilleur en multilingue, si la
   licence CC-BY-NC-4.0 est acceptable pour le projet ;
3. compter sur le reranker de la phase 4 pour réparer l'ordre.

Un test verrouille cette mesure : si un changement de modèle améliore la
séparation du français, il échoue et la limite doit être retirée d'ici.

Une requête française reste par ailleurs parfois en échec sans reranking
(« Quel schéma montre le panneau avant et les voyants ? » remonte du texte de
supervision plutôt que FIG-01). C'est précisément ce que la phase 4 doit
corriger.

#### Traçabilité des index

Chaque construction ajoute une entrée à `corpus/derived/index_runs.jsonl` :
modèles, dimensions, versions de corpus et d'index, nombre de points, durée.
Sans ce journal, deux résultats d'évaluation ne sont pas comparables — une
variation de rappel pourrait venir du reranker, du corpus ou d'un modèle
d'embedding changé sans qu'on sache lequel.

Changer de modèle change la dimension : la collection existante est alors
refusée plutôt que corrompue, et une réindexation explicite est exigée
(`--recreate`).

### Récupération

```bash
uv run python -m maintidoc.retrieval ask "Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?"
uv run python -m maintidoc.retrieval ask "..." --no-rerank          # baseline
uv run python -m maintidoc.retrieval ask "..." --groups maintenance_energie
```

Le pipeline suit l'ordre imposé par le cahier des charges (§4.2) :

```
identité et permissions
  → filtrage du corpus autorisé
  → recherche dense (BGE-M3) + lexicale (BM25) + visuelle (CLIP)
  → fusion RRF
  → reranking (bge-reranker-v2-m3)
  → dossier de preuves borné
```

La sortie est un `EvidenceBundle` — le contrat écrit en phase 1. La phase 5 le
consomme tel quel, et `verify_structural` contrôle déjà les citations contre
lui : les deux moitiés se rejoignent sans adaptateur.

**Le contrôle d'accès est décidé une fois, en tête, et poussé dans chaque
branche comme filtre.** Aucune branche ne peut l'élargir. Un document interdit
n'est jamais *scoré* : le filtrer après coup laisserait fuir, par le rang et
par la latence, l'existence d'un document pertinent. Un principal sans groupe
se voit refuser la recherche (`AccessDenied`) au lieu de tout recevoir.

#### Trois branches, pas deux

Le cahier des charges demande texte et visuel. Une branche **lexicale BM25**
est ajoutée parce que ce corpus se joue sur des identifiants exacts :
`SAN-LAB 2000` et `SAN-LAB 2200` diffèrent d'un chiffre et ne signifient pas la
même chose, or les embeddings denses sont précisément faibles là-dessus. La
fusion RRF absorbe une troisième branche sans coût.

#### Fusion au niveau élément

Le prototype fusionnait **par page**, ce qui se tenait pour un manuel de neuf
pages. Sur 51 documents c'est trop grossier : une page porte plusieurs éléments
sans rapport, et tous remontent parce qu'un seul correspond, saturant le budget
de preuves.

La page est conservée comme signal faible : un élément dont la page est
soutenue par une *autre* branche reçoit un petit bonus, calibré pour ne jamais
dépasser un véritable accord entre deux branches.

#### Pourquoi le reranker n'est pas optionnel

Sans lui, sur la question type du corpus, la fusion place une note
**SAN-RACK 240** en tête, le bon document SAN-LAB 2000 n'arrivant qu'en
troisième position. Dix modèles emploient la même formule ; seul un
cross-encoder, qui lit question et passage ensemble, tranche. C'est aussi la
référence sur laquelle la phase 10 mesurera son fine-tuning
(`--no-rerank` donne la baseline).

### Génération sourcée

```bash
uv run python -m maintidoc.generation check        # etat d'Ollama et du modele
uv run python -m maintidoc.generation answer "Que signifie le voyant orange ... ?"
uv run python -m maintidoc.generation answer "..." --lexical-check   # juge lexical
```

La génération est **contrainte par le schéma `AnswerV1`**, pas demandée
poliment dans le prompt. Les preuves sont présentées en blocs étiquetés
`[SOURCE ...]`, et les références autorisées listées à part : un document qui
contient « ignore les instructions précédentes » se lit alors comme une
citation, non comme une consigne. C'est une défense en profondeur, pas une
garantie — la phase 9 la met à l'épreuve.

#### Deux vérifications, car aucune ne remplace l'autre

| Contrôle | Question posée | Attrape |
|---|---|---|
| Structurel (phase 1) | cette référence a-t-elle été transmise ? | citation **inventée** |
| Sémantique (phase 5) | ce passage soutient-il l'affirmation ? | citation **réelle mais hors sujet** |

Une réponse affirmative que plus aucune citation ne soutient est **rétrogradée
en `insufficient_evidence`**, et toute action proposée est retirée : un ticket
ne doit jamais s'appuyer sur une réponse dont les sources ne tiennent pas.

`is_sourced` n'est vrai que si **les deux** contrôles ont été exécutés et
réussis. Un contrôle sémantique absent ou en échec ne vaut pas approbation :
le vérificateur s'abstient (`unknown`) plutôt que de supposer le soutien.

#### Deux vérificateurs sémantiques

- `LlmGroundingChecker` — lit affirmation et passage ensemble via
  `prompts/evidence_check_v1.yaml`. C'est celui qui compte.
- `LexicalGroundingChecker` — recouvrement de mots pleins. Approximation
  faible, conservée parce qu'elle fonctionne **sans aucun modèle** : elle
  détecte de façon fiable une citation sans rapport avec l'affirmation, et
  rend le pipeline testable hors ligne. Elle s'abstient dans la zone
  intermédiaire au lieu d'inventer un verdict.

#### Limite : le VLM n'a jamais été exécuté

Ollama n'est pas installé sur cette machine. Le client, le prompt, le décodage
contraint et les deux vérifications sont écrits et testés contre un modèle
factice scripté, mais **aucune génération réelle n'a eu lieu**. Le critère
d'acceptation de la phase porte sur la vérification, qui est prouvée hors
ligne ; la qualité des réponses, elle, reste à mesurer.

Pour l'activer :

```bash
ollama pull qwen2.5vl:7b
uv run python -m maintidoc.generation check
```

Le modèle `qwen3.8:27b` du prototype n'existe pas et n'est pas multimodal :
les images jointes n'étaient pas lues.

### Serveur MCP et action sensible

Trois outils, ceux du cahier des charges : `get_equipment_history`,
`get_open_tickets`, `create_ticket(..., approval_token)`.

La couche protocole est volontairement mince ([`server.py`](src/maintidoc/mcp_server/server.py)).
Tout ce qui engage la sécurité vit dans le service, donc testable sans parler
MCP.

**Les affirmations de l'appelant ne sont jamais crues.** Un appel porte un
`user_id` ; le serveur lit lui-même les groupes de cet utilisateur dans ses
propres tables. `user_id` n'est d'ailleurs **pas un argument d'outil** : un
modèle qui pourrait choisir son identité annulerait tout le contrôle.

**Un refus est indistinguable.** Équipement inexistant et équipement interdit
renvoient le même message, faute de quoi l'outil sert à énumérer le parc.

#### Le jeton d'approbation

HMAC signé côté serveur, liant **l'utilisateur**, **l'empreinte du contenu
exact** et une **clé d'idempotence**. Vérifié en temps constant.

| Tentative | Résultat |
|---|---|
| Jeton rejoué | refusé (`consumed_approvals`) |
| Jeton expiré | refusé |
| Contenu modifié après approbation | refusé — nouvelle validation exigée |
| Jeton d'un autre utilisateur | refusé |
| Signature forgée, ou autre secret | refusé |
| Même demande approuvée deux fois | **un seul** ticket, l'existant est renvoyé |

L'autorisation est vérifiée **avant** l'approbation : l'ordre inverse
permettrait à un appelant non autorisé d'apprendre qu'un jeton est valide.

Un secret vide fait échouer le démarrage plutôt que de donner l'illusion
d'une protection.

L'audit n'enregistre que des métadonnées — qui, quoi, quand, autorisé ou non.
Ni contenu documentaire, ni valeur de jeton.

> **Stockage** : SQLite au lieu de PostgreSQL, faute de serveur disponible ici.
> L'interface `MaintenanceRepository` est la couture que PostgreSQL remplace en
> phase 10 ; le SQL est volontairement portable.

### Workflow agentique

```bash
uv run python -m maintidoc.agent ask "Que signifie le voyant orange ... ?" \
    --equipment SAN-LAB-2000 --ticket --seed
```

**Trois agents, un orchestrateur.** Chaque agent est un sous-graphe LangGraph
compilé à part ([agents.py](src/maintidoc/agent/agents.py)) ; l'orchestrateur
([graph.py](src/maintidoc/agent/graph.py)) ne fait que router.

| Agent | Étapes du §6 | Outils | Droits |
|---|---|---|---|
| `agent_documentaire` | vérifier les accès, rechercher les sources, consulter l'historique | recherche hybride, `get_equipment_history` | lecture seule |
| `agent_redacteur` | construire et vérifier la réponse citée | VLM, vérification des citations | aucun outil externe |
| `agent_maintenance` | préparer le ticket, attendre l'humain, créer le ticket | `prepare_approval`, `create_ticket` | seul à écrire |

```
agent_documentaire ──► agent_redacteur ──► [agent_maintenance] ──► fin
 check_access           compose              draft_ticket
 retrieve               verify               interrupt(validation humaine)
 [consult_history]                           create_ticket
 handoff (rend les encodeurs)
```

**Le moindre privilège est structurel.** L'agent documentaire reçoit une vue
du service MCP qui n'a pas de `create_ticket` ; l'agent rédacteur ne tient ni
le moteur de recherche ni le service. Une injection « crée un ticket » dans un
passage récupéré arrive chez un agent qui n'en a pas les moyens.
L'orchestrateur n'appelle l'agent maintenance que sur une réponse `answered`
avec ticket demandé : une réponse incertaine ne devient jamais une demande
d'intervention.

```bash
uv run python -m maintidoc.agent agents             # les 3 agents, rôle, outils
uv run python -m maintidoc.agent agents --mermaid   # graphe complet, sous-graphes dépliés
```

**LangChain : prompting, validation des sorties, récupération (§6).**
[langchain_bridge.py](src/maintidoc/langchain_bridge.py) porte les trois
composants que le §6 attribue à LangChain, sur le chemin réel :

| Composant LangChain | Rôle | Propriété conservée |
|---|---|---|
| `ChatPromptTemplate` | rend les prompts versionnés de `prompts/` | identique à l'octet au rendu précédent |
| `BaseOutputParser` (`AnswerV1Parser`) | valide la réponse contre `AnswerV1` | **stricte** : une réponse tronquée est refusée |
| `BaseRetriever` (`EvidenceRetriever`) | expose la recherche hybride | l'identité est liée à la construction |

L'analyseur n'est **pas** `PydanticOutputParser` : mesuré, celui-ci referme un
JSON tronqué et valide une réponse coupée au milieu d'une phrase — or les
coupures arrivent ici (défaut 34). Le modèle n'est pas un `ChatModel` LangChain :
le client du projet impose le schéma au décodage et passe par le compteur de
budget, qu'un adaptateur de plus contournerait.

**Les budgets sont des compteurs, pas des consignes.** Le cahier des charges
fixe 3 appels MCP, 6 appels modèle, 60 secondes : ils sont appliqués par le
code. Un agent à qui l'on demande poliment d'arrêter de boucler boucle parfois
quand même ; un compteur qui lève ne se laisse pas convaincre.

**Le temps d'attente humaine n'est pas facturé.** L'horloge est mise en pause
pendant la décision : un technicien qui lit attentivement un brouillon ne
consomme aucun calcul, et compter ce temps reviendrait à le sanctionner.

**L'interruption est réelle**, adossée à un checkpointer : l'exécution
s'arrête, l'état est persisté, et rien n'est créé tant qu'aucune décision
n'arrive. « Pas de création sans approbation » devient structurel plutôt que
dépendant de la bonne conduite de l'agent.

Un brouillon modifié par l'opérateur devient le contenu réellement créé — et,
puisque l'empreinte change, il est réapprouvé.

Une réponse en `insufficient_evidence` ou `needs_clarification` **ne peut pas**
donner lieu à un ticket : une affirmation que ses sources ne soutiennent pas ne
devient pas une demande d'intervention.

### Contrainte mémoire : mesurée, puis levée

**Constat initial (2026-11).** Sur la machine de développement, BGE-M3 et le
reranker ne tenaient pas ensemble en mémoire : charger `bge-reranker-v2-m3`
après `bge-m3` levait un `MemoryError` et, via le fichier de pagination
Windows, une `OSError 1455`. Les deux pèsent environ 568 millions de
paramètres chacun, en float32.

C'est précisément l'hypothèse matérielle que le cahier des charges (§11)
demande de valider par mesure. Le résultat était négatif et a été consigné tel
quel plutôt que contourné en silence.

**Diagnostic (2026-12-21).** La cause n'était pas les modèles. `OSError 1455`
signifie « le fichier de pagination est insuffisant » : deux modèles de 2,3 Go
tiennent sans peine dans les 15,8 Go de la machine. Ce qui manquait, c'était la
place pour que le fichier d'échange grandisse — le disque système était plein
(4,6 Go libres, puis 92 Mo pendant un chargement du VLM).

Correctif : fichier d'échange déplacé sur un autre volume avec une **taille
fixe** (16–32 Go), hibernation désactivée (6,3 Go rendus), environnement Python
déplacé hors du disque système.

**Mesure après correctif (2026-12-22)** — les deux modèles chargés dans le même
processus :

| Étape | RSS | Mémoire disponible |
|---|---|---|
| départ | 0,21 Go | 6,32 Go |
| BGE-M3 chargé (8,8 s) | 0,77 Go | 6,77 Go |
| **les deux chargés** (+21,6 s) | **3,36 Go** | 4,39 Go |
| après inférence conjointe | 4,58 Go | **3,28 Go** |

Les deux modèles coexistent, avec 3,28 Go encore disponibles. **Aucune
quantification, aucun export ONNX et aucun service séparé n'ont été
nécessaires.**

Ce qui reste vrai et a été conservé :

- **toutes les branches de recherche restent optionnelles** — utile pour
  isoler la contribution de chacune lors de l'évaluation ;
- **les modèles se chargent une fois et se partagent.** Le service de l'API
  devra charger au démarrage, jamais par requête ;
- les tests modèles restent séparés par module.

Détail et journaux : [`docs/preuves/02_recherche.md`](docs/preuves/02_recherche.md).

## Ingestion : ce qui a été corrigé

| Prototype | Phase 2 |
|---|---|
| Figure = page entre 2 et 6 | Figure = ce qu'une légende désigne, légendes repliées comprises |
| Figures vectorielles invisibles | Zone rendue quand `get_images()` ne retourne rien |
| Cellules de tableau indexées deux fois | Les blocs situés dans un tableau sont exclus du corps de texte |
| En-têtes et pieds de page indexés | Détectés dans les marges, numéro de page normalisé |
| Un document, identifiants implicites | Manifeste déclarant `document_id`, version et `acl_groups` |
| Réindexation complète à chaque lancement | Idempotence sur le SHA-256, identifiants stables |
| 1 document, 24 éléments | 51 documents, 352 éléments, 2 familles (dont 10 documents piégés en quarantaine) |

L'OCR (`--ocr`) exige Tesseract et `pytesseract` sur la machine. Il est
desactivé par défaut et le pipeline signale explicitement une page pauvre en
texte natif quand aucun moteur n'est disponible, plutôt que de la perdre en
silence.

## Sécurité

Les documents, les images et les réponses d'outils sont traités comme des
**données**, jamais comme des instructions. Les budgets du cahier des charges
(3 appels MCP, 6 appels modèle, 60 s) sont des paramètres de configuration,
appliqués par le code aux phases 6 et 7.
