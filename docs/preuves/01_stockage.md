# Preuve 01 — Industrialiser le stockage vectoriel (phase 1)

Date : 2026-12-21 · Phase officielle 1 · **Partie code : faite. Partie
execution : en attente de Docker.**

> *Critere de la feuille de route :* remplacer les index locaux · PGVector ou
> Qdrant · separation index textuel / visuel · metadonnees et provenance ·
> persistance et mise a jour.
>
> *Cahier des charges §3 :* « PostgreSQL pour les metadonnees ; MinIO pour les
> fichiers. »

## 1. Ce qui manquait

L'etat d'ouverture de la phase :

| Element | Avant |
|---|---|
| Vecteurs | Qdrant en **mode embarque**, pas un serveur |
| Metadonnees | fichiers `documents.json` et `elements/*.jsonl` |
| Binaires | systeme de fichiers, sous `corpus/derived/objects/` |

L'architecture etait juste : `ContentStore` est un `Protocol`, et son
implementation locale porte en commentaire « *Implemented over MinIO in phase
10* ». La couture existait ; rien ne la remplissait.

## 2. Ce qui a ete ecrit

### `docker/compose.infra.yaml`

Les trois services, **volumes lies a `D:/maintidoc/data/`**. Le disque systeme
n'a pas la place, et une image Docker sans limite a deja sature C: une fois
(voir [preuve 00](00_machine.md)).

### `src/maintidoc/ingestion/backends.py`

| Classe | Role |
|---|---|
| `MinioContentStore` | objets adresses par SHA-256, URI `minio://<sha>.<ext>` |
| `PostgresMetadataStore` | registre des documents et metadonnees des elements |
| `build_corpus_store()` | fabrique : bascule **seulement si configure** |
| `backend_summary()` | dit ou l'on ecrit, avant d'ecrire |

Deux decisions tenues :

* **L'URI reste opaque.** Un objet est designe par `minio://<sha256>.<ext>`,
  jamais par un chemin ni un nom de seau. Changer de stockage ne reecrit aucune
  citation deja produite.
* **`acl_groups` est une colonne `TEXT[]` avec un index GIN**, pas un champ
  enfoui dans du JSON. La phase 4 filtre **avant** de scorer ; ce filtre doit
  pouvoir s'appuyer sur un index.

Schema : `documents` (cle `document_id`, index sur `sha256` pour
l'idempotence) et `elements` (cle `(document_id, element_id)`, index GIN sur
`acl_groups`, index sur `equipment_family` et `(document_id, page)`).

### `CorpusStore` rendu injectable

```python
CorpusStore(root, content=..., metadata=...)
```

Sans arguments, le comportement est **exactement celui d'avant**. C'est ce qui
permet aux 192 tests existants de continuer a passer sans modification, et aux
tests hors ligne de ne dependre d'aucun service.

La bascule est **explicite** : un DSN vide ou une cle MinIO absente laisse le
stockage local en place. Une variable oubliee ne fait pas ecrire ailleurs qu'on
ne croit.

## 3. Defaut de la phase 0 corrige

`qdrant-client` et `pytesseract` etaient **importes sans etre declares** dans
`pyproject.toml` : chaque `uv sync` les supprimait, et c'est ce qui a casse la
premiere execution apres le redemarrage. Corrige, avec en prime une separation
utile :

| Extra | Contenu | Poids |
|---|---|---|
| `retrieval` | `qdrant-client` (apporte numpy) | leger |
| `embeddings` | `sentence-transformers` | **tire torch, ~2,5 Go** |
| `infra` | `psycopg[binary]`, `minio` | leger |

On peut desormais indexer et chercher sans installer torch.

## 4. Tests

`tests/test_phase1_infra.py` — **9 tests**, marques `infra`, ignores
proprement quand les services ne repondent pas. Un test qui echoue faute de
serveur ne dit rien sur le code.

| Test | Ce qu'il etablit |
|---|---|
| `test_minio_roundtrip` | ecriture, lecture, existence |
| `test_minio_is_content_addressed` | memes octets, meme URI — figure stockee une fois |
| `test_minio_refuses_a_foreign_uri` | une URI `local://` est rejetee, pas devinee |
| `test_record_roundtrip` | le document et ses compteurs survivent |
| `test_record_save_is_idempotent` | reecrire met a jour, ne duplique pas |
| `test_find_by_sha256` | la cle d'idempotence est interrogeable |
| `test_elements_roundtrip_and_replace` | la reingestion **remplace** |
| `test_element_keeps_its_access_groups` | `acl_groups` survit ; `readable_by` reste vrai |
| `test_corpus_store_delegates_to_postgres` | l'idempotence passe par le backend injecte |

Etat courant : **192 passed, 21 deselected** (12 modeles + 9 infra), ruff
propre.

## 5. Deux obstacles rencontres, dont un hors de notre portee

### 5.1 Docker est bloque sous la couche logicielle — virtualisation BIOS

Docker Desktop 4.103 a ete installe et configure (`DataFolder = D:\docker`,
verifie dans le journal du backend). Deux obstacles successifs :

| Obstacle | Diagnostic | Etat |
|---|---|---|
| Noyau WSL2 absent | `wsl --version` inconnu ; « Le fichier noyau WSL 2 est introuvable ». Les mises a jour Windows etaient **interrompues**, donc le noyau n'est jamais arrive. | **Resolu** par `wsl --update --web-download` → WSL 3.0.5.0, noyau 6.18.58.1 |
| Virtualisation materielle | `virtualizationFirmwareEnabled: false`, `hypervisorPresent: false`, `HCS_E_HYPERV_NOT_INSTALLED` | **Non resolu — action BIOS requise** |

Journal du backend Docker :

```
WSL2 is not supported with your current machine configuration.
systemModel: HP Pavilion Gaming Laptop 15-dk2xxx
virtualizationFirmwareEnabled: false
Wsl/Service/RegisterDistro/CreateVm/HCS/HCS_E_HYPERV_NOT_INSTALLED
```

La virtualisation materielle est **desactivee dans le micrologiciel**. Aucun
correctif logiciel n'y change quoi que ce soit, et Windows 11 Famille ne
propose pas le moteur Hyper-V en repli (`"Windows Home can't run the Hyper-V
backend"`, releve dans le meme journal).

Correctif : redemarrer, entrer dans le BIOS (touche F10 sur ce modele HP),
**System Configuration → Virtualization Technology → Enabled**.

### 5.2 MinIO n'est plus distribue

Constat du 2026-12-21, en tentant de recuperer le binaire :

```
HTTP 410 Gone
« The open-source MinIO Server, MinIO Client (mc) and MinIO KES projects are
  archived and no longer maintained. MinIO does not provide product support,
  security updates, or security advisories for them. »
```

La derniere publication GitHub (`RELEASE.2025-10-15T17-29-55Z`) ne porte **plus
aucun binaire** : zero fichier attache.

**Le cahier des charges (§3) designe nommement MinIO.** Le composant a ete
archive depuis la redaction du sujet. C'est un ecart entre l'enonce et l'etat
du monde, a signaler plutot qu'a contourner en silence.

Consequence pour le code : **aucune.** `MinioContentStore` parle le protocole
**S3** a travers le client Python `minio`, qui reste publie. Il fonctionne sans
modification contre n'importe quel serveur compatible S3 — SeaweedFS, Garage,
ou l'offre commerciale qui a succede a MinIO. Seul le serveur change, pas
l'interface. C'est precisement ce que la couture `ContentStore` protegeait.

## 5.3 Preuves produites malgre les obstacles

Deux des quatre criteres de la phase ne dependent ni de Docker ni de MinIO.
Ils ont ete executes et mesures ce jour.

### Persistance des index apres redemarrage — **atteint**

> *Critere :* « Index texte/visuel persistants et recuperables apres
> redemarrage. »

Trois processus distincts, aucun partage de memoire :

| Processus | Action | Resultat |
|---|---|---|
| 1 | `retrieval build` | 316 points texte, 46 points visuels, 41 documents, 2,2 s |
| 2 | `retrieval stats` — **interpreteur neuf** | **316 / 46 relus**, horodatage et versions conserves |
| 3 | `retrieval search` — **sans reconstruire** | resultats classes rendus, FIG-01 du SAN-LAB 2000 trouvee |

L'index survit a la fin du processus qui l'a ecrit. Le journal d'indexation
conserve les versions (`index dev, corpus dev`) et les modeles employes, ce
qui rend deux resultats d'evaluation comparables.

### Provenance et droits sur chaque element — **atteint**

> *Critere :* « Elements relies a document_id, version, page, element_id,
> equipment_type et authorized_groups. »

```
Elements total                    : 317
Documents                         : 41
Elements sans provenance complete : 0
```

| Famille d'equipement | Elements |
|---|---|
| `san` | 171 |
| `onduleur` | 146 |

Le cahier des charges (§2) exige **exactement deux familles** : c'est le cas.

| Groupe d'acces | Elements lisibles |
|---|---|
| `maintenance` | 259 |
| `maintenance_san` | 171 |
| `maintenance_energie` | 146 |
| `responsable_maintenance` | 58 |

| Methode d'extraction | Elements |
|---|---|
| `native` | 297 |
| `render` | 20 |

`extraction` est conserve par element : la phase 6 doit pouvoir separer ce qui
vient de la couche texte native de ce qui vient d'un rendu ou de l'OCR, sans
quoi la mesure melange deux qualites de source.

Exemple complet :

```
document_id        = OND-300-ALAR
document_version   = 1.0
document_sha256    = d11c816966b82f02d27e3b5762584ce7161769a3691fd4fffc7658d0b82888aa
page               = 1
element_id         = p01_table_01
equipment_family   = onduleur
acl_groups         = ('maintenance', 'maintenance_energie')
ref                = OND-300-ALAR:p1:p01_table_01
```

**Reserve explicite :** ces deux preuves portent sur le stockage **local**.
Elles etablissent que le modele de donnees et la persistance sont corrects ;
elles n'etablissent pas que PostgreSQL et un stockage objet S3 les servent.
Ce dernier point reste ouvert.

## 5.4 PostgreSQL — execute et mesure

La virtualisation etant inaccessible, PostgreSQL a ete installe en **binaires
natifs** (EDB 16.10), sans Docker, sans droits administrateur.

> **Incident releve :** le port 5432 etait deja occupe par une **autre
> instance PostgreSQL** presente sur la machine (`could not bind IPv4 address
> "127.0.0.1": Permission denied`). Le cluster du projet a ete place sur le
> **port 5433** plutot que de toucher a une base appartenant a un autre
> travail. Donnees sous `D:/maintidoc/data/pgdata`.

### Defaut de conception trouve par l'execution

La premiere ingestion a echoue :

```
DETAIL:  Key (document_id)=(SAN-MAN-001) is not present in table "documents".
```

Le pipeline ecrit **les elements puis l'enregistrement du document**. Cet
ordre est deliberé : l'enregistrement est le **marqueur de validation**, si
bien qu'une interruption en cours d'ingestion ne laisse jamais un document
marque comme traite alors qu'il ne l'est qu'a moitie — `is_up_to_date` exige
les deux. Ma cle etrangere imposait l'ordre inverse et **detruisait cette
propriete de reprise sur incident**.

C'est le schema qui avait tort, pas le pipeline. La cle etrangere a ete
retiree ; l'integrite reste tenue par le pipeline, et la decision est
commentee dans le schema pour qu'elle ne soit pas « corrigee » plus tard.

**Ce defaut etait invisible en test unitaire** : les tests inseraient le
document avant ses elements. Seule l'execution sur le vrai corpus l'a revele.

### Resultats

| Preuve | Commande | Resultat |
|---|---|---|
| Ingestion vers PostgreSQL | `ingestion ingest --force` | **41 documents, 317 elements, 2 familles** |
| Idempotence | `ingestion ingest` | **41/41 ignores**, aucune ecriture |
| Persistance apres arret/redemarrage | `pg_ctl stop -m fast` puis `start` | **41 / 317 intacts** |
| Relecture applicative apres redemarrage | `ingestion ingest` | 41 ignores, aucune reingestion |
| Tests cibles | `pytest -m infra` | **6 passed**, 3 ignores (MinIO absent) |

Comptes lus directement en SQL, identiques au stockage local :

```
 documents | elements | docs_avec_elements
-----------+----------+--------------------
        41 |      317 |                 41

 equipment_family | count        groupe                  | count
------------------+-------      -------------------------+-------
 onduleur         |   146       maintenance             |   259
 san              |   171       maintenance_san         |   171
                                maintenance_energie     |   146
                                responsable_maintenance |    58
```

### Le filtre d'acces s'appuie bien sur un index

C'etait la justification du choix `TEXT[]` + index GIN plutot qu'un champ
JSON. Verifiee, pas supposee :

```
EXPLAIN SELECT count(*) FROM elements WHERE acl_groups && ARRAY['maintenance_san'];

 Aggregate
   ->  Bitmap Heap Scan on elements
         Recheck Cond: (acl_groups && '{maintenance_san}'::text[])
         ->  Bitmap Index Scan on elements_acl_idx
               Index Cond: (acl_groups && '{maintenance_san}'::text[])
```

Et un groupe inconnu ne voit **rien** : `0` element. Le refus est le defaut.

## 6. Ce qui reste

Docker Desktop n'est pas utilisable et exige une intervention BIOS. Les
quatre preuves d'execution de la phase restent donc a produire :

1. `docker compose -f docker/compose.infra.yaml up -d` — les trois services.
2. Reingestion des 41 documents **vers PostgreSQL et MinIO**.
3. Second passage : **aucune ecriture**, idempotence contre les vrais services.
4. `docker compose restart` puis relecture : **persistance apres redemarrage**.

Plus la bascule de Qdrant en mode serveur (`MAINTIDOC_QDRANT_LOCAL=false`),
que le code accepte deja via `--qdrant-url`.

**Le critere d'acceptation de la phase 1 n'est pas atteint tant que ces
quatre points ne sont pas executes et mesures.** Le code est ecrit et teste
contre des contrats ; il n'a pas encore vu un serveur.

### Chemin de contournement engage

La virtualisation etant hors de portee, les services sont installes en
**binaires natifs Windows**, qui n'exigent ni virtualisation ni droits
administrateur :

| Service | Voie native | Etat |
|---|---|---|
| PostgreSQL | binaires EDB 16.10, port 5433 | **installe, execute, mesure** |
| Objets S3 | MinIO indisponible ; substitut compatible S3 a retenir | a trancher |
| Qdrant | mode embarque, deja persistant | **persistance prouvee** |

Docker reste la cible de la phase 7 : `docker/compose.infra.yaml` est ecrit et
servira des que la virtualisation sera activee. Le contournement sert a
**produire les preuves de la phase 1 maintenant**, pas a remplacer le
deploiement reproductible exige au §11.
