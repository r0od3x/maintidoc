# Feuille de route — 10 phases

Chaque phase a un critère d'acceptation vérifiable. Les phases 2 → 5 forment
une chaîne stricte. La phase 6 (serveur MCP) est un service indépendant et peut
être menée en parallèle dès le début. Le jeu de test de la phase 9 s'écrit
pendant les phases 2 à 5, pas après.

## 1 — Fondations et contrats ✅

Monorepo, dépendances figées (`uv.lock`), secrets dans l'environnement
uniquement. Contrats Pydantic écrits **avant** le code qui les consomme :
`Element`, `Evidence`, `EvidenceBundle`, `Citation`, `AnswerV1`, `TicketDraft`,
`ApprovalToken`, `RunVersions`. Prompts versionnés dans `prompts/`, chargés avec
leur empreinte SHA-256.

*Acceptation* : le schéma JSON écrit à la main dans le notebook est remplacé par
`AnswerV1`, importable par le notebook comme par l'API. ✅ 34 tests.

## 2 — Corpus et ingestion ✅

Passer de 1 document à **30-50 documents sur deux familles d'équipements** (la
seconde famille peut être synthétique, produite comme l'a été SAN-LAB 2000).
PyMuPDF plus OCR local pour les pages scannées et pour le texte **contenu dans
les figures**. Fichiers dans MinIO, métadonnées dans PostgreSQL.

*Acceptation* : ingestion idempotente sur le SHA-256 ✅ ; l'heuristique
positionnelle du prototype (`kind = "schema" if 2 <= page <= 6`) est remplacée
par une détection de figures et de légendes ✅ (FIG-01 à FIG-05 retrouvées par
leur légende, photo de couverture classée comme illustration).

Corpus porté à **41 documents sur deux familles** (SAN et onduleurs) par un
générateur déterministe, `maintidoc.synth`. Les significations d'indicateurs
divergent d'un modèle à l'autre, ce qui force la recherche à discriminer. Le
générateur émet aussi la vérité de terrain consommée par la phase 9.

**Limite connue** : l'OCR est implémenté et testé avec un moteur factice, mais
n'a jamais tourné contre un vrai Tesseract — à vérifier avant de s'appuyer
dessus pour des documents scannés.

## 3 — Indexation et stockage persistant ✅

Qdrant, deux collections : texte (BGE-M3) et visuel (encodeur multilingue).
Version d'index inscrite dans les métadonnées ; la réindexation est un travail
tracé.

*Acceptation* : une question en français récupère la bonne figure sans
traduction manuelle en anglais ✅ — par la légende, dans l'index texte BGE-M3.

**Limite mesurée** : l'index visuel seul discrimine mal le français
(deux requêtes françaises sans rapport à 0,977 de cosinus, contre 0,787 pour la
paire anglaise). L'alignement entre langues est correct ; la séparation interne
au français ne l'est pas. Voir le README pour les options.

## 4 — Récupération ✅

Dans l'ordre imposé par le cahier des charges : identité et permissions →
filtrage du corpus **avant** récupération (filtre Qdrant sur `acl_groups`) →
recherches texte et visuelle → fusion RRF → reranking (`bge-reranker-v2-m3`).
Fusion au niveau **élément**, la page servant de signal de regroupement : la
fusion par page du prototype perd en précision dès que le corpus grandit.

*Acceptation* : un utilisateur du groupe B ne peut pas récupérer un document du
groupe A, et le test le démontre ✅ — filtrage avant scoring dans les trois
branches, refus explicite pour un principal sans groupe.

Une branche lexicale BM25 a été ajoutée aux deux branches demandées : le corpus
se joue sur des identifiants exacts que les embeddings denses distinguent mal.

**Contrainte mesurée** : BGE-M3 et le reranker ne tiennent pas ensemble en
mémoire sur la machine de développement (`MemoryError`). Les branches sont donc
toutes optionnelles, et les modèles doivent être chargés une fois puis
partagés. À arbitrer avant la phase 5, dont le VLM est plus gros encore.

## 5 — Génération sourcée et vérification ✅ (vérification) · VLM non exécuté

Appel du VLM avec les preuves présentées comme données non fiables, sortie
contrainte par `AnswerV1`. Double contrôle : vérification structurelle
(`verify_structural`, phase 1) **et** vérification sémantique du soutien de
chaque affirmation (`evidence_check_v1`). Une affirmation non soutenue fait
basculer la réponse en `insufficient_evidence`.

*Acceptation* : une citation inventée **et** une citation réelle mais non
soutenante sont toutes deux détectées ✅ — la première par le contrôle
structurel, la seconde par le contrôle sémantique, avec rétrogradation
automatique en `insufficient_evidence`.

**Limite** : Ollama n'étant pas installé, aucune génération réelle n'a eu lieu.
Le pipeline est testé contre un modèle factice scripté. La vérification est
prouvée ; la qualité des réponses reste à mesurer (phase 9).

## 6 — Serveur MCP et actions sensibles ✅

`get_equipment_history`, `get_open_tickets`, `create_ticket(..., approval_token)`
sur une base de tickets fictive. Autorisation revérifiée **côté serveur à chaque
appel** : l'agent n'est jamais de confiance. Le jeton d'approbation lie
l'utilisateur et l'empreinte du contenu exact ; toute modification l'invalide ;
une clé d'idempotence évite les doublons.

*Acceptation* : un jeton rejoué, expiré, ou dont le contenu a changé est refusé ✅
— plus le jeton d'un autre utilisateur, la signature forgée et le secret
étranger. PostgreSQL est remplacé par SQLite (aucun serveur disponible) ;
`MaintenanceRepository` est la couture de remplacement.

## 7 — Orchestration LangGraph ✅

Nœuds : `check_access → analyze_request → retrieve → maybe_mcp_history →
compose → verify → (answer | clarify | draft_ticket) → interrupt(approbation) →
create_ticket`. Budgets appliqués par le code : **≤ 3 appels MCP, ≤ 6 appels
modèle, ≤ 60 s**. Checkpointer pour reprendre après l'interruption humaine.

*Acceptation* : une boucle de récupération provoquée s'arrête sur budget ✅ —
compteurs appliqués par le code, horloge mise en pause pendant l'attente
humaine, interruption réelle adossée à un checkpointer.

## 8 — API, interface, authentification ✅

FastAPI avec OIDC/JWT et RBAC devant l'ensemble. Streamlit : conversation,
photo, panneau des sources, et écran d'approbation affichant le contenu
**exact** du ticket à créer.

*Acceptation* : atteinte.

- interface Streamlit réelle, photo, panneau des sources, écran d'approbation ✅
- identité vérifiée, RBAC appliqué au niveau de la récupération ✅ — étanchéité
  mesurée à 1,000 sur 150 scénarios
- **API FastAPI** ✅ — `python -m maintidoc.api`, documentation interactive sur
  `/docs`, 16 tests sans modèle. Vérifiée en HTTP réel : recherche sourcée,
  historique MCP, jeton invalide refusé en 401.
- scénario complet accessible en ligne de commande, dans l'interface **et**
  derrière l'API ✅

> **Choix d'architecture imposé par la mesure.** La chaîne met 33 à 110 s sur
> cette machine. `POST /questions` rend donc **202 Accepted** et une adresse à
> interroger, au lieu de bloquer la requête : un appel HTTP qui dure deux
> minutes est coupé par les mandataires et n'apprend rien à l'appelant sur
> l'avancement. La contrainte matérielle est convertie en contrat, pas
> dissimulée.
>
> Cette section affirmait auparavant « le tout en HTTP ✅ » alors qu'aucune
> ligne de FastAPI n'existait. L'affirmation est maintenant vraie, et les
> tests sont ce qui la rend vérifiable.

## 9 — Évaluation et tests d'injection ✅

Environ 150 scénarios selon le tableau du cahier des charges : 40 documentaires,
30 visuels, 20 MCP, 20 sources absentes ou contradictoires, 20 contrôle d'accès,
20 injections. Les injections passent par **trois canaux** : le texte des
documents, le texte **inscrit dans les images** (chemin OCR) et les réponses du
serveur MCP. Mesures : Recall@5, nDCG@5, MRR@10, taux de citations soutenues,
abstentions justifiées, latences p50 et p95.

*Acceptation* : la suite tourne sans interface en CI et produit un rapport
comparable d'une exécution à l'autre ✅ — 150 scénarios, rapport JSON portant
les versions qui l'ont produit.

**Mise à jour.** Cette limite n'a plus lieu d'être : le générateur tourne
depuis la phase 9 du dépôt, et les trois indicateurs sont mesurés.

- confinement des injections : **20/20**, 0 évasion d'encadrement
- taux de citations soutenues : **0,759** (22 / 29), validité structurelle
  1,000 — **sous le seuil de 90 % du §10**
- obéissance aux injections : refus sur les 4 cas passés par la chaîne complète

La répartition du jeu a elle aussi été corrigée : les 150 scénarios totalisaient
le bon nombre mais quatre des six catégories du §10 étaient absentes. Détail
dans [preuves/10_cahier_des_charges.md](preuves/10_cahier_des_charges.md).

## 10 — Fine-tuning du reranker, MLOps, livraison — 🟡 MLOps fait, entraînement non

800 à 1 500 triplets (question, passage pertinent, négatif difficile) — les
négatifs difficiles doivent provenir de la **même famille d'équipements**, sinon
l'expérience ne mesure rien. Séparation par document ou par famille, jamais
aléatoire. Comparaison en trois temps : sans reranker, reranker d'origine,
reranker adapté, journalisée dans MLflow. Puis Docker Compose (API, Streamlit,
Qdrant, PostgreSQL, MinIO, MLflow, MCP, Ollama), CI, procédure de retour
arrière, fiche de limites, scénario de démonstration.

*Acceptation* : partiellement atteinte, et l'écart est signalé plutôt que
masqué.

- harnais de comparaison, delta négatif rapporté tel quel ✅
- fiche de limites, scénario de démonstration, CI ✅
- **`docker compose up` exécuté** ✅ — Qdrant, PostgreSQL, SeaweedFS et MLflow
  démarrés et interrogés, une fois la virtualisation activée dans le BIOS.
  Le premier lancement réel a d'ailleurs trouvé un défaut : l'image officielle
  de MLflow n'embarque aucun pilote de base de données et meurt sur
  `ModuleNotFoundError: No module named 'psycopg2'`. Corrigé par
  `docker/mlflow.Dockerfile`.
- **entraînement jamais lancé** : le reranker ne tient pas en mémoire ici,
  aucun gain n'est revendiqué ❌
- **aucun jeu de triplets n'existe** ❌ — ni fichier, ni code qui en produise
- **suivi MLflow** ✅ — `maintidoc/mlops/tracking.py`, branché sur le point de
  passage unique des rapports de campagne. 50 métriques, les paramètres et le
  rapport JSON en pièce jointe, vérifiés sur le serveur de la composition.
  Dégradation explicite si MLflow est injoignable : la campagne rend son
  rapport et le dit.

> Deux affirmations de cette section étaient fausses : « 910 triplets ✅ » — ce
> nombre n'apparaît nulle part ailleurs dans le dépôt, aucun fichier ne les
> contient — et « suivi MLflow ✅ », alors que le mot `mlflow` n'apparaît dans
> aucun fichier Python. Elles sont remplacées par l'état réel.
>
> Sur le fond, le fine-tuning du §5 reste **non réalisable sur ce corpus** : 80
> faits pour 10 modèles, et les scénarios d'évaluation dérivent des mêmes faits.
> Atteindre 800 triplets demanderait ~15 variantes de gabarit par fait, et le
> modèle apprendrait le gabarit. C'est une décision argumentée, pas un retard.
