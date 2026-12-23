# Phase 11 — L'API HTTP et le suivi d'experiences

> Les deux composants du §3 qui manquaient. Tous deux etaient **coches** dans
> la feuille de route avant d'exister.

## 1. Ce qui etait affirme, et ce qui etait vrai

| Affirmation de `ROADMAP.md` | Realite au moment de la verification |
|---|---|
| « le scenario complet passe par l'API, le tout en HTTP ✅ » | aucun module FastAPI ; `fastapi` n'etait qu'un extra optionnel |
| « suivi MLflow ✅ » | le mot `mlflow` n'apparaissait dans **aucun fichier Python** |

Les deux sont maintenant vrais. Ce document est ce qui le prouve.

## 2. L'API

`src/maintidoc/api/` — `python -m maintidoc.api`, documentation interactive
sur `/docs`.

| Route | Role |
|---|---|
| `GET /sante` | etat du service, sans jeton |
| `GET /version` | modele, point de reprise, generation disponible ou non |
| `POST /recherche` | recherche sourcee, **synchrone** |
| `POST /questions` | pose une question, **202 + adresse a interroger** |
| `GET /questions/{id}` | avancement et resultat |
| `GET /questions/{id}/approbation` | le contenu exact a approuver |
| `POST /questions/{id}/approbation` | tranche la decision |
| `GET /equipements/{id}/historique` | historique MCP |

### 2.1 Pourquoi `202` et pas `200`

La chaine complete met **33 a 110 s** sur cette machine. Une requete HTTP qui
bloque deux minutes est un mauvais contrat : les mandataires coupent, les
navigateurs abandonnent, et l'appelant n'a aucun moyen de distinguer un
travail qui avance d'un travail mort.

`POST /questions` accepte donc le travail et rend une adresse a interroger.
**C'est une contrainte materielle convertie en choix d'architecture**, pas un
contournement — et c'est le seul point ou l'API s'ecarte du diagramme de
cadrage, qui la montrait synchrone.

La recherche seule reste synchrone : son p95 mesure **3,1 ms**. C'est la
generation qui est lente, pas la recherche.

### 2.2 Ce que l'API n'a pas le droit de faire

Elle n'implemente aucune regle metier. Le filtre d'acces reste **dans la
recherche**, l'approbation reste une interruption du graphe adossee au point
de reprise SQLite, les budgets du §9 restent comptes par le graphe. L'API
ajoute exactement deux choses : l'identite verifiee a l'entree, et la file.

Un test le verifie de l'exterieur : deux techniciens de familles differentes
posent la meme question et recoivent des sources disjointes.

### 2.3 La fuite laterale evitee

Un identifiant de travail aurait suffi a lire la question d'un autre
technicien. `GET /questions/{id}` rend donc **404 et non 403** quand le
travail appartient a quelqu'un d'autre : distinguer les deux revelerait son
existence.

### 2.4 Verification

16 tests sans modele (`tests/test_phase11_api.py`), plus une verification en
HTTP reel sur le port 8010 :

```
/sante           HTTP 200
/version         HTTP 200
/openapi.json    HTTP 200
/docs            HTTP 200

recherche authentifiee :
    SAN-2000-NOTE:p1:p01_text_01       | p1
    SAN-2000-MANU:p2:p02_fig_01_ocr    | p2
    SAN-2000-NOTE:p1:p01_fig_01_ocr    | p1

sans jeton : HTTP 401
```

La preference d'equipement fonctionne a travers l'API : la question nomme le
SAN-LAB 2000, et les trois preuves viennent de ce modele.

### 2.5 Un defaut que les tests n'ont pas vu

Les 16 tests passaient pendant que l'API s'effondrait au premier appel reel :

```
AttributeError: 'Evidence' object has no attribute 'text'
```

Le substitut utilise dans les tests portait `text` ; le contrat reel porte
`excerpt`, parce qu'une preuve visuelle peut n'avoir que sa legende. **Un
substitut qui s'ecarte du contrat ne teste que lui-meme.** Le faux est
corrige pour suivre `Evidence`, et la verification en HTTP reel est ce qui a
trouve l'ecart.

## 3. Le suivi MLflow

`src/maintidoc/mlops/tracking.py`, branche sur `_write` — le point de passage
**unique** de tous les rapports de campagne.

```
python -m maintidoc.evaluation spec --mlflow
```

Resultat verifie sur le serveur de la composition : **50 metriques**, les
parametres, et le rapport JSON en piece jointe dans SeaweedFS.

### 3.1 Trois defauts, aucun visible a la lecture

| Defaut | Symptome | Cause |
|---|---|---|
| Emoji sur console Windows | execution creee **vide**, bloquee en `RUNNING` | MLflow ecrit « 🏃 View run… » sur la sortie standard ; en cp1252 cela leve `UnicodeEncodeError` **dans** la bibliotheque |
| Arobase refusee | **tout le lot** de metriques rejete | MLflow n'accepte pas `@` dans un nom ; nos indicateurs s'appellent `succes@5`, `ndcg@5`, `recall@20` |
| `boto3` absent cote client | piece jointe perdue | MLflow televerse **depuis le processus appelant**, pas depuis son serveur |

Le premier est le plus instructif : notre propre filet attrapait l'exception
et la campagne continuait, mais l'execution restait creee et vide. Un
indicateur absent se voit ; un indicateur vide se lit comme un zero.

### 3.2 Deux principes tenus

- **La degradation est explicite.** MLflow injoignable : la campagne rend son
  rapport et dit pourquoi elle n'a pas journalise. Elle ne plante pas et ne
  fait pas semblant.
- **Un echec de piece jointe ne jette pas les metriques.** Le televersement a
  son propre filet : il passe par S3, qui peut manquer, alors que les
  metriques sont deja enregistrees.

### 3.3 L'aplatissement

Les rapports sont imbriques sur trois niveaux
(`recherche.par_famille.visuel.ndcg@5`) et MLflow ne prend que des scalaires.
Sans aplatissement, seules les cles de surface seraient comparables d'une
execution a l'autre. Les booleens deviennent 0 ou 1 — `seuil_90_atteint` est
la courbe la plus parlante du §10.

## 4. Ce que cela change pour le §3

| Composant du §3 | Avant | Maintenant |
|---|---|---|
| FastAPI | absent | ✅ verifie en HTTP reel |
| MLflow | absent du code | ✅ 50 metriques, pieces jointes |
| Docker Compose | jamais lance | ✅ 5 services demarres et interroges |

385 tests passent, 36 deselectionnes (modeles et infrastructure).
