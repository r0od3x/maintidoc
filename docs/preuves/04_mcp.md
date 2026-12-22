# Phase 4 — Connecter MCP : preuves

Phase officielle 4 (= phase 6 du depot). Les outils, le jeton d'approbation et
les refus etaient deja ecrits et testes **hors ligne**, en appelant le service.
Cette phase les fait passer par le protocole, et porte les tickets sur
PostgreSQL comme le §3 l'exige.

## 1. Un vrai client MCP, sur stdio

Il manquait un point d'entree : le serveur etait constructible
(`build_mcp_server`) mais pas lancable. `python -m maintidoc.mcp_server
--user <id> --database <fichier>` le lance desormais sur le transport stdio.

Rien n'est ecrit sur la sortie standard en dehors du protocole : stdio la
reserve aux messages JSON-RPC, et une seule ligne de trace egaree rend la
session illisible pour le client. Les traces vont sur la sortie d'erreur.

### Poignee de main et annonce des outils

```
serveur   : maintidoc-maintenance
protocole : 2025-06-18

  - get_equipment_history   requis ['equipment_id']   additionalProperties False
  - get_open_tickets        requis ['equipment_id']   additionalProperties False
  - create_ticket           requis ['equipment_id', 'title', 'description',
                                    'approval_token']
                            additionalProperties False
```

Les trois outils du sujet, et aucun autre.

### L'identite n'est pas un argument

| Outil | Proprietes acceptees |
|---|---|
| `get_equipment_history` | `equipment_id`, `limit` |
| `get_open_tickets` | `equipment_id` |
| `create_ticket` | `equipment_id`, `title`, `description`, `approval_token` |

Aucun outil n'expose `user_id`. L'identite vient de la configuration de la
session serveur. Un modele qui pourrait choisir son identite rendrait tous les
controles d'acces decoratifs ; ce n'est donc pas une information que
l'appelant peut poser — verifie ici **a travers le protocole**, pas seulement
dans le code.

## 2. Les six refus, rejoues a travers le transport

Le jeton legitime est forge avec le meme secret que le serveur, puis degrade
cas par cas. On ne teste donc pas « un jeton invalide est refuse », mais
**voici exactement ce qui doit etre lie, et chaque lien rompu refuse**.

| # | Cas | Refus obtenu |
|---|---|---|
| 1 | aucune approbation | `Jeton d'approbation illisible` |
| 2 | jeton illisible | `Jeton d'approbation illisible` |
| 3 | signature alteree | `Signature d'approbation invalide` |
| 4 | emis pour un autre utilisateur | `Approbation emise pour intrus, utilisee par tech-san` |
| 5 | contenu modifie depuis l'approbation | `Le contenu du ticket a change depuis l'approbation` |
| 6 | approbation expiree | `Approbation expiree` |
| 7 | rejeu du jeton legitime | meme ticket, `created = False` |

### Ce que la premiere tentative a appris

Les cas 4 et 6 ont d'abord rendu tous les deux `Signature d'approbation
invalide` au lieu de leur message propre. Ce n'est pas un defaut : la
signature **couvre** `user_id` et `expires_at`, donc falsifier l'un ou l'autre
casse d'abord la signature, et le controle specifique n'est jamais atteint. Le
systeme echoue fermé, et sans rien divulguer sur la raison.

La consequence est qu'on ne peut atteindre ces controles qu'avec un jeton
**authentique mais inapplicable** : emis pour de bon au nom d'un autre
utilisateur, ou emis dans le passe et donc correctement signe sur une date
d'expiration echue. Reecrits ainsi, les deux cas rendent leur message exact.

C'est une meilleure demonstration que la premiere : elle montre **l'ordre des
defenses**. L'integrite d'abord, l'applicabilite ensuite.

### Etat final

```
tickets ouverts apres 6 refus + 2 appels legitimes : 2
  - TCK-9EAE3C654B | Avertissement thermique a confirmer sur site
  - TCK-SEED00001  | Avertissement thermique a confirmer
```

Six refus n'ont rien ecrit. Deux appels legitimes avec le meme jeton ont cree
**un** ticket.

## 3. Les tickets sur PostgreSQL

`MaintenanceRepository` ecrivait sur SQLite, faute de serveur, et annoncait
son interface comme la couture prevue pour la bascule. C'est cette couture qui
est remplie : `PostgresMaintenanceRepository` offre les memes methodes et les
memes types de retour, donc le service et la couche MCP ne changent pas d'une
ligne.

Ce qui change vraiment d'un moteur a l'autre :

| SQLite | PostgreSQL |
|---|---|
| `?` | `%s` |
| `INSERT OR REPLACE` / `OR IGNORE` | `ON CONFLICT ... DO UPDATE` / `DO NOTHING` |
| `AUTOINCREMENT` | `GENERATED ALWAYS AS IDENTITY` |
| dates en TEXT ISO, a reparser | `TIMESTAMPTZ`, rendues en `datetime` |
| `sqlite3.IntegrityError` | `psycopg.errors.UniqueViolation` |

La derniere ligne est la seule qui porte un risque. Ces deux exceptions
portent les proprietes de securite du depot — unicite de la cle d'idempotence,
usage unique d'une approbation. Les manquer ne casserait **aucun test de
lecture**, et rendrait pourtant un rejeu possible. C'est pourquoi les tests de
cette phase portent d'abord sur elles.

L'index unique partiel se transpose tel quel, verifie en base :

```sql
CREATE UNIQUE INDEX tickets_idempotency ON public.tickets
    USING btree (idempotency_key) WHERE (idempotency_key IS NOT NULL)
```

### Execution sur PostgreSQL 16.10

| Etape | Resultat |
|---|---|
| Schema cree, 10 equipements, 30 interventions | ✅ |
| Lecture de l'historique | 3 interventions |
| Creation sans approbation | **refusee** |
| Creation avec approbation | `TCK-86FDB87387`, `created_at` de type `datetime` |
| Rejeu de la meme approbation | meme ticket, `created = False` |
| Contenu modifie apres approbation | **refusee** |
| Approbation expiree | **refusee** |
| Journal d'audit | **12 lignes**, refus compris |

Le journal retient les refus autant que les succes — c'est ce qui en fait une
piste d'audit et non un compteur de reussites.

## 4. Un defaut de conception corrige en chemin

Le correctif d'idempotence du semis, ecrit en phase 3, atteignait
`repository.connection.execute("... where ticket_id = ?")` : il traversait
l'interface du depot pour parler a sa connexion, avec un marqueur propre a
SQLite. Invisible tant qu'un seul moteur existait, fatal des le second —
`the query has 0 placeholders but 1 parameters were passed`.

`ticket_by_id()` a donc ete ajoute aux deux depots, et le semis passe
desormais par l'interface. Le defaut est instructif : **un code qui contourne
une abstraction ne se signale qu'au moment ou cette abstraction sert enfin a
quelque chose.**

## 5. Tests

`tests/test_phase4_postgres.py` — **12 tests**, marques `infra`.

| Test | Ce qu'il verrouille |
|---|---|
| `test_the_same_idempotency_key_returns_the_existing_ticket` | **la traduction de `UniqueViolation`** |
| `test_a_duplicate_identifier_without_a_key_still_raises` | une vraie collision reste une erreur |
| `test_several_tickets_may_have_no_key` | l'index partiel laisse coexister les NULL |
| `test_an_approval_is_single_use` | **usage unique, cote stockage** |
| `test_created_at_comes_back_as_a_datetime` | plus de chaine a reparser |
| `test_closed_tickets_are_not_open` | filtrage du statut |
| `test_equipment_upsert_does_not_duplicate` | `ON CONFLICT DO UPDATE` |
| `test_groups_are_read_from_the_server` | les groupes ne viennent pas de l'appelant |
| `test_interventions_come_back_newest_first` | tri sur `timestamptz` |
| `test_the_audit_records_refusals_as_well` | la piste d'audit garde les refus |

```
pytest -m infra  : 12 passed, 9 skipped   (les 9 : MinIO, hors service)
pytest           : 223 passed
```

## 6. Deux reserves

1. **Les erreurs sont dans la charge utile, pas dans le protocole.** Toutes
   les reponses d'erreur reviennent avec `isError: false` et un JSON
   `{"error": ...}`. Un client MCP ne peut donc pas distinguer un succes d'un
   refus au niveau du protocole, et doit inspecter le contenu. A reprendre :
   le protocole prevoit `isError` pour cela.

2. **Mes propres scripts de mesure ont menti deux fois.** Ils lisaient la cle
   `tickets` quand le serveur rend `open_tickets`, et affichaient donc
   « 0 ticket » juste apres en avoir cree un. Verification faite en base avant
   toute conclusion : les tickets y etaient, avec le bon statut. Le serveur
   n'etait pas en cause — le script l'etait.
