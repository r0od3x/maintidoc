# Cadrage et architecture — livrable 1 du §13

> Objectifs, périmètre, diagrammes, flux de données et risques.
>
> Ce document décrit **le système construit**, pas celui qui avait été imaginé.
> Les deux diffèrent, et le §5 dit en quoi — c'est l'essentiel de ce qu'il y a
> à comprendre sur ce projet.

## 1. Objectif

Un assistant documentaire **multimodal et agentique** pour la maintenance
industrielle : un technicien pose une question en français, éventuellement
accompagnée d'une photo, et reçoit une réponse **sourcée** — chaque affirmation
renvoie à une page et, s'il y a lieu, à une figure d'un document réel. Quand
l'action demandée est sensible (créer un ticket d'intervention), le système
s'arrête et attend une **approbation humaine**.

Trois propriétés priment sur la qualité de la rédaction :

1. **Ne jamais affirmer sans source.** Une réponse non étayée est rejetée par
   le contrat `AnswerV1` avant d'atteindre l'utilisateur.
2. **Ne jamais franchir une frontière d'accès.** Un technicien énergie ne doit
   pas voir une baie SAN, même indirectement par une citation.
3. **Ne jamais agir sans accord.** Aucun ticket ne se crée sans décision
   humaine explicite, y compris si le processus redémarre entre-temps.

## 2. Périmètre

**Dans le périmètre**

- 2 familles d'équipements : baies de stockage SAN et onduleurs
- 10 modèles, 41 documents de maintenance générés (+ 10 notes piégées de test)
- Français uniquement
- Questions documentaires, localisation de figures, historique d'interventions,
  préparation de tickets
- Modèle vision-langage à **poids ouverts**, exécuté localement

**Hors périmètre**

- Toute donnée client ou document propriétaire réel : le corpus est synthétique
- L'anglais et les autres langues
- L'exécution d'actions de maintenance : le système prépare, il n'agit pas
- Le diagnostic autonome : le système cite, l'humain conclut

## 3. Architecture réelle

```mermaid
flowchart TD
    Q["Question + photo optionnelle"] --> ACL["Contrôle d'accès<br/>(groupes du mandataire)"]
    ACL -->|refusé| STOP["arrêt : access_denied"]
    ACL -->|autorisé| R

    subgraph R["Récupération"]
        direction LR
        D["Dense<br/>BGE-M3"]
        L["Lexicale<br/>BM25"]
        V["Visuelle<br/>CLIP"]
        D & L & V --> F["Fusion RRF<br/>au niveau élément"]
        F --> P["Préférence équipement"]
        P --> RR["Reclassement"]
    end

    R --> B["Dossier de preuves borné"]
    B --> G["Génération<br/>Qwen2.5-VL via Ollama"]
    G --> VER["Vérification<br/>structure + ancrage"]
    VER -->|non étayé| CLAR["needs_clarification"]
    VER -->|étayé| A["AnswerV1 sourcée"]
    A --> T{"Action sensible ?"}
    T -->|non| OUT["Réponse"]
    T -->|oui| H["⏸ Interruption<br/>attente d'approbation"]
    H -->|approuvé| TK["Ticket créé via MCP"]
    H -->|refusé| NO["Aucune création"]
```

Les branches dense et visuelle sont **désactivées par défaut** sur la machine de
développement : 4 Go de VRAM ne permettent pas de garder BGE-M3 en mémoire
pendant qu'Ollama charge le modèle de génération. Le coût de cette coupe est
mesuré, pas supposé — voir [FICHE_LIMITES.md](FICHE_LIMITES.md) §3.2.

## 4. Flux de données

| Étape | Entrée | Sortie | Où |
|---|---|---|---|
| Ingestion | PDF | éléments typés (texte, tableau, schéma) + OCR | `ingestion/` |
| Stockage | éléments | PostgreSQL (métadonnées) + S3 (binaires) | `CorpusStore` |
| Indexation | éléments | Qdrant : 351 points texte, 46 visuels | `retrieval/` |
| Récupération | question + mandataire | dossier de preuves borné | `retrieval/retriever.py` |
| Génération | dossier | `AnswerV1` JSON | `generation/` |
| Vérification | réponse + dossier | verdicts d'ancrage par citation | `generation/grounding.py` |
| Action | brouillon de ticket | ticket, après approbation | `mcp_server/` |

**Le filtre d'accès s'applique avant la recherche, pas après.** Filtrer les
résultats aurait laissé les documents interdits influencer le classement.

## 5. Les diagrammes d'origine, et ce qu'ils ne disent plus

Quatre diagrammes datent du cadrage initial et du prototype. Ils sont conservés
parce qu'ils documentent l'intention de départ — mais **ils ne décrivent pas le
système livré**, et plusieurs de leurs composants n'ont jamais existé.

| Diagramme | Ce qu'il montre |
|---|---|
| [Architecture agentique RAG](diagrams/01-architecture-vision-initiale.png) | la **vision initiale** : frontends multiples, backend FastAPI |
| [Pipeline RAG multimodal](diagrams/02-pipeline-prototype.png) | le **prototype** : 1 manuel de 9 pages, sur Mac M3 |
| [Feuille de route](diagrams/03-feuille-de-route.png) | le découpage en phases, avant exécution |
| [Évolution des modèles](diagrams/04-evolution-modeles-multimodaux.png) | contexte général, hors périmètre technique |

### Ce qui a changé, et pourquoi

| Diagramme | Réalité | Raison |
|---|---|---|
| Backend **FastAPI** | **écrit et vérifié** | `python -m maintidoc.api` — mais asynchrone, voir ci-dessous |
| Base vectorielle **PGVector** | **Qdrant** | choisi pour la fusion multi-branches |
| Indexation **LlamaIndex** | code propre | LlamaIndex ne subsiste que dans `demo/` et `legacy/` |
| **Qwen3.8:27B** | **Qwen2.5-VL 3B / 7B** | 27B ne tient pas dans 4 Go de VRAM |
| Discord, Telegram, WhatsApp, Gradio | **Streamlit seul** | périmètre volontairement réduit |
| 1 manuel, 9 pages, Mac M3 36 Go | 51 documents, 352 éléments, RTX 3050 4 Go | corpus porté au §2, machine imposée |

Ces écarts ne sont pas des retards : ce sont des décisions prises **sous
mesure**, chacune documentée là où elle a été prise.

**L'API diffère du diagramme sur un point qui compte.** Le schéma la montre
comme un appel synchrone : question d'un côté, réponse de l'autre. La chaîne
met 33 à 110 s sur cette machine, donc `POST /questions` rend **202 Accepted**
et une adresse à interroger. Un appel HTTP de deux minutes est coupé par les
mandataires, et n'apprend rien à l'appelant sur l'avancement. La recherche
seule, elle, reste synchrone : son p95 est de 3,1 ms.

## 6. Risques

| Risque | Gravité | État |
|---|---|---|
| **Matériel sous-dimensionné** — le §11 suppose 24 Go de VRAM, la machine en a 4 | élevée | **réalisé.** p95 à 33–39 s contre 30 s demandées. Aucun réglage logiciel ne le corrige |
| **Corpus synthétique** — généré par gabarit, non représentatif | élevée | **réalisé.** Rend le fine-tuning du §5 non réalisable, et les figures sans texte |
| **Citations non étayées** — le modèle cite juste et argumente à côté | moyenne | **réalisé et mesuré** : 0,759 contre 0,90 demandé |
| **Injection par le contenu documentaire** | élevée | **maîtrisé.** 20/20 encadrées, 0 évasion, 10 documents piégés en quarantaine |
| **Fuite entre groupes d'accès** | élevée | **maîtrisé.** Étanchéité 1,000 sur 150 scénarios, 0 fuite |
| **Création d'un ticket sans accord** | élevée | **maîtrisé.** 0 création sur 10 scénarios, vérifié dans la table |
| **Index verrouillé à un seul processus** | moyenne | **levé** par Qdrant en mode serveur dans la composition Docker |
| **Dépendance à un service externe** | faible | aucune : modèle local, pas d'appel réseau sortant |

## 7. Où trouver les preuves

Chaque affirmation chiffrée de ce document renvoie à une mesure :

- [preuves/](preuves/) — onze documents, un par phase, avec les commandes
- [FICHE_LIMITES.md](FICHE_LIMITES.md) — les 19 défauts et leur état
- [DEMO_SOUTENANCE.md](DEMO_SOUTENANCE.md) — les sept points du §14
- [preuves/10_cahier_des_charges.md](preuves/10_cahier_des_charges.md) — le jeu
  de test du §10 et les deux objectifs non tenus
