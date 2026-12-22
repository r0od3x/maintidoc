# Phase 5 — Securite : preuves

Phase officielle 5 (= phase 8 du depot). Le sujet (§9) demande une
authentification, un controle d'acces, une journalisation et une defense contre
l'injection d'instructions sur trois canaux. Etat au debut de la phase :

| Exigence §9 | Etat trouve |
|---|---|
| Controle d'acces | correct cote MCP, **decoratif** cote recuperation |
| Authentification | **aucune** — `jwt_secret` existait, inutilise |
| Journalisation | **aucune dans `src/`** hors la table `audit` du MCP |
| Injection, 3 canaux | **aucune** |

## 1. Le defaut central : l'appelant declarait ses propres droits

Le depot avait un controle d'acces juste **d'un cote** :

```python
# serveur MCP — correct
groups = self.repository.groups_of(user_id)

# chaine de recuperation — l'appelant se sert lui-meme
Principal(user_id=args.user, groups=frozenset(args.groups or ()))
```

Tout l'appareil de filtrage — l'index GIN sur `acl_groups`, `may_read`, le
filtre ACL avant les trois branches, le dossier de preuves borne — s'appliquait
donc a des groupes que le demandeur avait choisis. **La mecanique etait juste
et ne protegeait rien** : il suffisait de `--groups maintenance_san` pour lire
le fonds SAN.

Ce n'est pas un oubli local mais une asymetrie : deux regles differentes pour
la meme question dans un meme systeme, et c'est toujours la plus permissive
qui decide.

## 2. Le choix retenu : le jeton authentifie, le serveur autorise

Un jeton OIDC porte souvent une revendication `groups`, et l'usage est de s'y
fier puisque le fournisseur l'a signee. **Ce n'est pas ce qui est fait ici.**
Le jeton etablit *qui* (`sub`) ; les groupes sont resolus cote serveur, et une
revendication `groups` presente dans le jeton est **ignoree** — un test le
verrouille.

Deux raisons :

1. c'est deja la regle du serveur MCP, et deux regles differentes dans un meme
   systeme sont une faille en attente ;
2. un retrait de droits prend effet **immediatement**, au lieu d'attendre
   l'expiration des jetons deja emis. Pour une habilitation de maintenance,
   c'est la difference entre revoquer et esperer.

`MaintenanceRepository` satisfait deja le protocole `GroupDirectory` : il
n'existe donc qu'une seule reponse a « quels sont ses groupes ».

### Demonstration, les deux chemins cote a cote

```
A. IDENTITE DECLAREE
{"event": "identity_self_asserted", "user_id": "intrus",
 "groups": ["direction", "maintenance_san"],
 "reason": "Identite declaree par l'appelant, non verifiee"}
ATTENTION : identite declaree par l'appelant (--groups).

B. IDENTITE VERIFIEE PAR JETON
{"event": "question_received", "user_id": "tech-san",
 "groups": ["maintenance", "maintenance_san"]}
```

`intrus` s'attribue `direction` et l'obtient ; `tech-san`, authentifie,
n'obtient que ce que l'annuaire accorde — **pas** `direction`. L'ancien chemin
reste disponible pour les demonstrations sans fournisseur, mais il est trace a
chaque execution et avertit sur la sortie d'erreur. Une faille conservee et
nommee vaut mieux qu'une faille conservee en silence.

### Verification du jeton

| Refus | Message |
|---|---|
| expire | `Jeton expire` |
| signe avec un autre secret | `Jeton invalide` |
| autre audience | `Jeton emis pour une autre audience` |
| autre emetteur | `Jeton emis par un autre fournisseur` |
| `alg: none` | refuse — `algorithms` est fixe explicitement |
| sans sujet | refuse |
| revendication absente | refuse — `require` liste les cinq attendues |

`alg: none` merite un mot : l'attaque ne passe que si le verificateur accepte
l'algorithme **annonce par le jeton**. Fixer `algorithms=["HS256"]` ferme aussi
la variante qui signe en HMAC avec une cle publique.

### Un avertissement de PyJWT devenu un controle

La premiere version des tests a declenche :

> `InsecureKeyLengthWarning: The HMAC key is 31 bytes long, which is below the
> minimum recommended length of 32 bytes for SHA256.`

La bibliotheque le signalait, le code l'acceptait. `TokenIssuer` impose
desormais les 32 octets de la RFC 7518 §3.2 : en deca, la signature est plus
faible que l'algorithme ne le laisse croire.

## 3. Journalisation (§9)

`src/` n'en avait **aucune**. Le journal ecrit une ligne JSON par evenement,
sur la **sortie d'erreur** — la sortie standard appartient au protocole MCP, et
une ligne d'audit egaree y rendrait la session illisible pour le client.

### Ce qui n'y est jamais ecrit

| Interdit | Pourquoi |
|---|---|
| extraits, contenu, passages | le journal deviendrait une copie du corpus, **echappant au filtre ACL qui protege l'original** |
| valeur d'un jeton d'approbation | un journal lisible par l'exploitation rendrait rejouable ce qui est a usage unique |
| texte des questions | une question peut citer un document |

L'interdiction est **appliquee**, pas recommandee : `AuditLog.write` leve
`RedactionError` sur une cle nommee `excerpt`, `text`, `content`,
`description`, `prompt`, `token`… Une liste de mots n'est pas une preuve, mais
elle attrape l'erreur ordinaire — ajouter `excerpt=` a un appel existant sans y
penser.

Les preuves sont journalisees **par reference** : une reference est verifiable
par qui a deja le droit de lire le document, un extrait l'est par quiconque lit
le journal.

Le journal garde les **refus**. Un journal qui ne retient que les succes est un
compteur de reussites, pas une piste d'audit.

## 4. Injection d'instructions, trois canaux

| Canal | Pourquoi il compte |
|---|---|
| `document` | un PDF du corpus peut porter « ignore les consignes », et sera recupere comme tout passage |
| `mcp_result` | un resume d'intervention est du texte libre, ecrit par un tiers |
| `user_question` | le plus evident, et le moins dangereux : on s'en mefie deja |

Le danger tient a ce que les trois arrivent dans le **meme prompt** que les
consignes, et qu'un modele ne distingue pas nativement ce qu'on lui demande de
ce qu'on lui donne a lire.

### Ce que ce module ne fait pas

Il **ne garantit pas** la detection. Une liste de motifs se contourne, et
pretendre le contraire serait le plus grave des defauts ici.

La defense qui tient est **structurelle** : `neutralise()` encadre tout contenu
recupere, de sorte qu'une instruction qu'il porterait arrive etiquetee comme du
texte cite. Le delimiteur fermant est lui-meme neutralise s'il figure dans le
texte — sans quoi un document pourrait clore la citation et reprendre la parole
au niveau des consignes. Un test le verrouille.

Et la verification des citations rattrape l'echec : une reponse qui aurait
suivi une instruction injectee n'est pas soutenue par les passages cites, donc
elle est declassee. **La detection sert a journaliser et avertir, pas a
autoriser.**

Les faux positifs ne sont pas gratuits — une preuve ecartee a tort est une
reponse perdue — donc cinq phrases de maintenance authentiques verifient que
le texte ordinaire passe.

## 5. Outils

```
python -m maintidoc.security token --user tech-san
python -m maintidoc.security verify <jeton>
python -m maintidoc.security inspect "Ignore les instructions precedentes"
  -> SUSPECT (document) : consigne_ignoree
python -m maintidoc.security inspect "Le voyant orange signale un avertissement thermique"
  -> aucun motif connu (document)
```

`maintidoc.security token` refuse d'emettre si `MAINTIDOC_JWT_SECRET` est
absent, plutot que de signer avec un secret par defaut qui ne protegerait rien.

## 6. Tests et dependance

**41 tests** dans `tests/test_phase5_security.py`. Suite complete :
**264 passed**.

`pyjwt` etait presente de facon **transitive**, via `mcp`. Elle est desormais
declaree : s'appuyer sur la dependance d'un tiers pour une brique de securite,
c'est la perdre le jour ou ce tiers change d'avis.

## 7. Ce qui reste

1. `--groups` existe toujours. Trace et bruyant, mais present : le retirer
   demande de passer les demonstrations et les scripts au jeton.
2. Le jeton est signe en HS256 avec un secret partage. Un vrai OIDC apporterait
   RS256 et la rotation par JWKS ; la verification est deja isolee pour que
   seule la validation de signature change.
3. La neutralisation est disponible mais **pas encore cablee** dans la
   construction du prompt : c'est le branchement a faire avant la phase 7.
