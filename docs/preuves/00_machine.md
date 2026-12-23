# Preuve 00 — Préparation de la machine (phase 0)

Date : 2026-12-21 · Machine : GHALBI_REDA

## 1. Matériel réel

| Ressource | Valeur |
|---|---|
| Processeur | Intel Core i5-11300H, 4 cœurs, 3,10 GHz |
| Mémoire vive | 15,8 Go |
| GPU | NVIDIA GeForce RTX 3050 Laptop, **4 Go VRAM** |
| GPU intégré | Intel Iris Xe |
| Disque C: | 238 Go (NVMe KIOXIA), 5,7 Go libres à l'ouverture de la phase |
| Disque D: | 932 Go (WD10SPSX, disque mécanique interne), 819 Go libres |

L'hypothèse de GPU 24 Go du cahier des charges (§11) est **fausse sur ce
matériel**. Le §11 demande de valider cette hypothèse par mesure : c'est fait,
le résultat est négatif, et il est consigné ici plutôt que contourné.

## 2. Incident mesuré — saturation de C: pendant le chargement du VLM

Déroulé observé :

| Moment | C: libre |
|---|---|
| Avant chargement du modèle | 4,6 Go |
| Pendant l'exécution de `qwen2.5vl:7b` | **0,09 Go** |
| Après déchargement du modèle | 5,7 Go |

Cause : le **fichier d'échange de Windows est sur C:, en gestion automatique**.
Il a grandi jusqu'à **8,9 Go** pour absorber le chargement du modèle 7B, et a
consommé tout l'espace libre du disque système.

**C'est la cause première du `MemoryError` documenté dans le README**, et non
une limite de mémoire vive : deux modèles de 2,3 Go tiennent dans 15,8 Go. Le
constat du README reste exact ; son interprétation est à corriger.

Correctif requis (**droits administrateur, redémarrage**) : déplacer le fichier
d'échange sur D:. Voir § 6.

## 3. Environnement redirigé vers D:

| Variable | Valeur | État |
|---|---|---|
| `OLLAMA_MODELS` | `D:\ollama\models` | déjà en place |
| `HF_HOME` | `D:\hf_cache` | déjà en place |
| `UV_CACHE_DIR` | `D:\uv_cache` | déjà en place |
| `HUGGINGFACE_HUB_CACHE` | `D:\hf_cache\hub` | **ajouté** |
| `UV_PROJECT_ENVIRONMENT` | `D:\maintidoc\venv` | **ajouté** |

Fichier `.env` local créé (hors Git, couvert par `.gitignore`) :
modèle `qwen2.5vl:3b`, cache modèles sur `D:/maintidoc/models`.

Nettoyage : 1 382 fichiers temporaires de plus d'un jour supprimés (0,21 Go).
La corbeille (0,72 Go) a été laissée intacte.

## 4. Outils

| Outil | État |
|---|---|
| Ollama | **0.40.18**, installé sur `D:\ollama`, serveur démarré et répondant |
| `qwen2.5vl:3b` | présent — 3,2 Go, Q4_K_M, 3,8 Md paramètres, capacité `vision` |
| `qwen2.5vl:7b` | présent — 5,97 Go |
| uv | 0.12.23 |
| Python | 3.12.10 |
| Git | installé |
| Tesseract | **5.4.0**, présent dans `C:\Users\roode\Desktop\gestionfacture`, langues `fra`, `eng`, `osd` — ajouté au PATH |
| pytesseract | 0.3.13, installé et joignant bien le moteur |
| Docker Desktop | **absent** — installation à faire (droits administrateur) |

> **Correction prospective (phase 11).** Docker Desktop est installe (29.10.2)
> et la composition tourne. Les donnees sont placees sur `D:\docker`.


> Tesseract n'était pas absent : il avait été installé dans le dossier d'un
> autre projet (`gestionfacture`) et n'était donc ni sur le PATH, ni dans
> `Program Files`. Un `winget install --force` a lancé son **désinstalleur** ;
> l'opération a été interrompue avant toute suppression. Aucune réinstallation
> n'est nécessaire — seules la variable `PATH` et `TESSDATA_PREFIX` manquaient.

## 5. Vérification de la chaîne existante

Exécuté sur cette machine, ce jour :

| Étape | Résultat |
|---|---|
| `uv run pytest` | **192 passed** en 91 s (12 tests modèles désélectionnés) |
| `ingestion ingest` | 41 documents, 317 éléments, 2 familles |
| `ingestion ingest` (2e passage) | **41 documents ignorés** — idempotence confirmée |
| `retrieval build --fake` | 316 points texte, 46 points visuels, 3,1 s |
| `retrieval ask --fake --no-rerank` | 3 branches → RRF → 30 candidats → 6 preuves, **12 ms** |
| `generation check` | modèles locaux détectés |
| `agent ask` (VLM réel, 7B) | **exécution complète de bout en bout** |

### Résultat de l'exécution agentique réelle

```
Statut : needs_clarification
Réponse : « Le voyant orange fixe sur le SAN-LAB 2000 signifie un avertissement
thermique sur le contrôleur A. Cette signification est spécifique à ce modèle.
L'appliquer à un autre équipement conduirait à un contresens de diagnostic. »
Source : SAN-2000-NOTE:p1:p01_text_01
Budgets : mcp_calls=1, model_calls=1, retrieval_rounds=1, elapsed=229,626 s
Parcours : check_access -> retrieve (tour 1) -> consult_history (MCP)
           -> compose -> verify: needs_clarification
```

Le document cité est **le bon**, et la réponse signale d'elle-même la
divergence de signification entre modèles — ce que le corpus est conçu pour
provoquer.

> **À corriger dans le README et la feuille de route :** la mention « VLM non
> exécuté / aucune génération réelle n'a eu lieu » **n'est plus exacte**. Le
> dépôt contient d'ailleurs le commit `c21ba8a` « Première exécution réelle du
> VLM ». La documentation est en retard sur le code.

## 5 bis. Comparaison des deux modèles — même question, même corpus

| | `qwen2.5vl:7b` | `qwen2.5vl:3b` |
|---|---|---|
| Taille | 5,97 Go | 3,20 Go |
| Durée totale | **229,6 s** | **100,1 s** |
| Statut rendu | `needs_clarification` | `needs_clarification` |
| Conclusion technique | avertissement thermique, contrôleur A | identique |
| Citations produites | **1**, la bonne | **6**, dont 5 hors sujet |
| Incertitudes signalées | 1 | 3, dont une contradictoire |

Les deux modèles trouvent la bonne réponse et refusent tous deux de conclure
sans clarification. L'écart est ailleurs : **le 3B sur-cite**. Il joint cinq
documents d'autres modèles d'équipement (SAN-LAB 3000, 2200, SAN-RACK 120 et
240, UPS-LAB 500) à une réponse qui ne porte que sur le SAN-LAB 2000, et il
écrit « il n'y a pas de source spécifique pour le voyant orange sur le SAN-LAB
2000 » juste après avoir cité cette source.

C'est exactement le comportement que le corpus est construit pour révéler, et
c'est ce que la **vérification sémantique** des citations doit rattraper. La
mesure du taux de citations soutenues (phase 6, objectif ≥ 90 % au §10) sera
donc très différente entre les deux modèles.

**Arbitrage :** le 3B pour les boucles de développement et les 150 scénarios
(2,3 fois plus rapide), le 7B pour la démonstration et les mesures publiées.
Le choix est piloté par `MAINTIDOC_VLM_MODEL`.

## 5 ter. Correctif appliqué et test d'acceptation de la phase 0

### Mesures prises

| Action | Effet |
|---|---|
| Fichier d'échange déplacé sur `D:\pagefile.sys`, 16 384 / 32 768 Mo **fixes** | plus de croissance illimitée sur le disque système |
| `powercfg /h off` | `hiberfil.sys` supprimé, 6,3 Go rendus |
| Environnement Python déplacé sur `D:\maintidoc\venv` | les dépendances lourdes de la phase 2 n'iront pas sur C: |
| Ancien `.venv` de C: supprimé | 0,23 Go rendus |

Le registre fait foi :
`HKLM\SYSTEM\...\Memory Management\PagingFiles = D:\pagefile.sys 16384 32768`.

> Windows recrée malgré tout un `C:\pagefile.sys` dimensionné pour les vidages
> sur incident, indépendamment de ce réglage. Il est **borné par la politique
> de vidage**, non par l'espace libre : il ne peut donc plus reproduire la
> saturation. Le réduire demanderait `CrashDumpEnabled = 3` (vidage minimal).

### Test d'acceptation — même question, même modèle 7B, avant et après

| | Avant correctif | Après correctif |
|---|---|---|
| C: libre au repos | 4,6 Go | **8,1 Go** |
| C: libre **pendant** l'exécution | **0,09 Go** — saturation | **8,1 Go — stable** |
| Durée de l'exécution | 229,6 s | **162,9 s** |
| Statut rendu | `needs_clarification` | `needs_clarification` |
| Citation | `SAN-2000-NOTE:p1:p01_text_01` | identique |
| Suite de tests | 192 passed en 91 s | **192 passed en 38,7 s** |

**Critère d'acceptation de la phase 0 : atteint.** Le disque système reste
stable pendant un chargement complet du modèle 7B, là où la même opération le
saturait auparavant.

Contre-intuitivement, l'exécution est **29 % plus rapide** alors que la
pagination vise désormais un disque mécanique : la mémoire vive libérée par
l'arrêt de l'hibernation réduit le recours effectif à la pagination. Le gain
vient de la mémoire, pas du disque.

## 6. Écarts ouverts à la fin de la phase 0

1. ~~Fichier d'échange sur C:~~ — **résolu et vérifié par mesure.**
2. **Docker Desktop absent** — bloque la phase 1 (PostgreSQL, MinIO, Qdrant
   serveur). Installation à faire avec les droits administrateur, en plaçant
   l'image disque sur D:.
3. **`qdrant-client` et `pytesseract` non déclarés** dans `pyproject.toml`
   alors qu'ils sont utilisés : tout `uv sync` les supprime. À corriger en
   phase 1.
3. ~~Tesseract à réinstaller~~ — **résolu**, moteur et langue `fra` opérationnels.

## 7. Écart de conformité relevé — budget de temps (§9)

Le cahier des charges impose **60 secondes de traitement automatique** hors
attente humaine. Les deux exécutions mesurées ci-dessus ont duré **229,6 s** (7B) et
**100,1 s** (3B). **Aucune des deux n'a été interrompue.**

Cause : dans `agent/graph.py`, `budget.check_time()` est appelé **avant**
l'appel au modèle (lignes 82 et 134), jamais pendant ni après, et le client
Ollama n'impose aucun délai maximal. Un seul appel modèle long dépasse donc le
budget sans que rien ne l'arrête.

Le budget est déclaré et implémenté, mais **ne contraint pas le cas qui
compte**. Correctif à prévoir en phase 3 : délai maximal sur la requête Ollama,
et contrôle du temps après chaque appel et non seulement avant.

## 8. Autre défaut relevé

`agent ask --seed` échoue au second lancement :
`sqlite3.IntegrityError: UNIQUE constraint failed: tickets.ticket_id`.
L'amorçage de la base de maintenance n'est pas idempotent, alors que
l'ingestion du corpus l'est. À corriger en phase 4.
