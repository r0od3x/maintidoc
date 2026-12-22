# Phase 8 — Les murs materiels

> Mesures : `nvidia-smi`, `Win32_PageFileUsage`, `Win32_OperatingSystem`,
> `python -m maintidoc.agent ask`, `python -m maintidoc.evaluation retrieval`

Trois obstacles etaient classes « materiels » a la fin de la phase 7. L'un
n'en etait pas un, le deuxieme a ete mal diagnostique, et le troisieme l'est
bien. Cette phase les separe, corrige ce que le logiciel peut corriger, et
mesure ce qu'il ne peut pas.

---

## 1. Defaut 16 — ce n'etait pas le materiel, c'etait un redemarrage

`OSError 1455` se lit « le fichier de pagination est insuffisant ». C'est
trompeur : le code Windows est `ERROR_COMMITMENT_LIMIT`, et il signifie que le
systeme **refuse de reserver** la memoire, pas que le disque est plein.

| Source | Valeur |
|---|---|
| Registre `PagingFiles` (au prochain demarrage) | `D:\pagefile.sys 16384 32768` |
| `ExistingPageFiles` (actif) | `\??\C:\pagefile.sys` |
| `Win32_PageFileUsage` | `C:\pagefile.sys` — 4135 Mo alloues, **pic 899 Mo** |
| Limite de validation | **19,8 Go** (15,8 de RAM + ~4) |
| `D:\pagefile.sys` sur le disque | 17 179 869 184 octets (16 Go), cree |

Le deplacement du fichier d'echange, fait en **phase 0**, n'a jamais pris
effet : le fichier de 16 Go existe sur D, mais le systeme tourne toujours sur
celui de C. Le pic de 899 Mo sur 4135 alloues prouve que ce fichier n'a jamais
ete sature — c'est la **limite** qui est basse, pas le fichier qui deborde.

**Correctif : redemarrer.** Le registre est deja juste, aucun droit
administrateur n'est requis. Le redemarrage active les 16 Go sur D (792 Go
libres) et porte la limite de validation a ~32 Go.

C'est la cause des **3 erreurs sur 30** du bras avec reordonnanceur, et la
section 2 montre qu'elle explique aussi le defaut 11.

---

## 2. Defaut 11 — mal enonce, puis mesure correctement

### 2.1 « Le 7B ne se charge pas » est faux

Appele seul par Ollama, le 7B **repond** :

| Mesure | Valeur |
|---|---|
| Chargement | 61,9 s |
| Prompt | 23,4 jetons/s |
| Generation | 8,7 jetons/s |
| VRAM occupee | **1715 Mio** sur 4096 |

Le modele pese 6,0 Go pour 4,0 Go de VRAM : il n'a **jamais** pu tenir
entierement sur le GPU, et Ollama repartit les couches entre GPU et
processeur. L'erreur `failed to allocate buffer` de la phase 3 n'etait pas un
refus de chargement mais une collision avec les encodeurs deja residents.

### 2.2 Le vrai obstacle est la memoire centrale, pas la VRAM

| Configuration | Resultat mesure |
|---|---|
| 7B seul | ✅ repond |
| Chaine complete, encodeurs conserves | ❌ **SIGSEGV** |
| Chaine complete, 7B precharge | ❌ `OpenBLAS error: Memory allocation still failed` |
| Chaine complete, 3B precharge | ❌ charge en 2,5 s puis **SIGSEGV** en recherche |
| Chaine complete, encodeurs rendus | ✅ **plus de plantage**, `budget_exceeded` propre |

Les encodeurs tournent sur le **processeur** (`device="cpu"` par defaut) : ils
consomment donc la memoire centrale, pas la VRAM. Avec une limite de
validation a 19,8 Go, aucun modele resident ne tient a cote de l'inference
BGE-M3 — **y compris le 3B**, ce qui refute l'estimation « 3,2 + 2,5 Go
tiennent sans peine ».

### 2.3 Correctif logiciel : rendre les encodeurs avant de composer

Le graphe est **acyclique** : aucune arete ne revient sur `retrieve`. Une fois
le dossier de preuves constitue, BGE-M3 ne sert plus a rien. `release_encoders()`
le rend avant `compose`.

Resultat : le **SIGSEGV devient un `budget_exceeded` propre et comptabilise**.
Le parcours le trace :

```
check_access -> retrieve (tour 1) -> encodeurs rendus : BAAI/bge-m3
             -> compose -> arret: budget_exceeded
```

Un encodeur rendu **refuse** d'encoder plutot que de se recharger en silence :
un rechargement implicite cacherait une vingtaine de secondes a qui decide de
l'appeler. Desactive par defaut (`release_encoders=False`) car une interface
qui sert plusieurs questions paierait ce rechargement a chaque fois ; la
ligne de commande, qui traite une question par processus, l'active.

### 2.4 Le prechauffage : construit, mesure, revoque

Charger le modele avant d'armer le chronometre sort la mise en service du
budget. C'est juste sur le principe — charger un modele n'est pas traiter une
question — et **fatal en pratique ici** : precharger rend le modele resident
*pendant* la recherche, et la chaine meurt avant meme d'atteindre la
liberation censee lui faire de la place.

L'option existe (`--warmup`), elle est **desactivee par defaut**, et son aide
dit qu'elle tue le processus sur cette machine. A reessayer apres le
redemarrage de la section 1.

> **Revoque a son tour, en phase 9.** « Fatal en pratique ici » est vrai
> seulement avec la branche dense. Le prechauffage ne tue le processus que
> parce que BGE-M3 est charge en meme temps ; avec `--no-dense`, il n'y a
> aucun encodeur a loger et le prechauffage fonctionne. C'est meme lui qui
> rend la chaine complete possible : 67,5 s de chargement sortis du budget,
> puis 33 a 39 s de traitement. L'aide de l'option a ete corrigee en
> consequence. Voir [09_chaine_complete.md](09_chaine_complete.md) §5.

### 2.5 Ce que le logiciel ne peut pas acheter

Le seul ordre viable est : chercher (BGE-M3 seul) → rendre BGE-M3 → charger le
modele. Le chargement tombe donc **forcement dans le budget**, et il suffit a
lui seul a le depasser.

| Modele | Issue, budget §9 de 60 s |
|---|---|
| 3B, froid | `budget_exceeded` a 60,5 s, 1 appel modele |
| 7B, froid, encodeurs rendus | `budget_exceeded` a 60,3 s, 1 appel modele |

**Le budget du §9 est structurellement hors d'atteinte sur cette machine** —
non parce que la generation est lente, mais parce que le seul ordonnancement
sur qui ne plante pas impose un chargement a froid dans la fenetre mesuree.

> **Faux, et c'est la correction la plus importante de la phase 9.** La
> conclusion repose sur sa premiere phrase : « le seul ordre viable est
> chercher (BGE-M3 seul) → rendre BGE-M3 → charger le modele ». Cet ordre
> n'est le seul viable que si **BGE-M3 doit etre charge**. Or la mesure de la
> phase 6, deja disponible quand ces lignes ont ete ecrites, montrait la
> branche lexicale **competitive** ici — meilleure en classement et en
> latence (nDCG@5 0,533 contre 0,495 ; p95 4,6 ms contre 751 ms), moins bonne
> en couverture. Assez competitive, en tout cas, pour qu'on envisage de s'en
> contenter. Sans branche dense, aucun encodeur n'est charge, le prechauffage
> redevient possible, et le chargement sort du budget.
>
> Mesure : `answered` en **33,0 / 34,5 / 38,9 s**, trois executions, budget de
> 60 s tenu. Le mur n'etait pas la machine, c'etait une hypothese non
> questionnee sur la configuration de recherche.
>
> Ce qui reste vrai : **a froid et sans prechauffage**, le chargement de 67,5 s
> depuis le disque mecanique depasse le budget a lui seul (60,4 s mesures).

---

## 3. Le dossier de preuves : 40 % de prompt en moins, sans perte

Le prompt est le cout fixe de chaque appel, et le verificateur en fait un par
citation : l'economie se multiplie. Balayage sur les 150 scenarios.

| Caracteres | succes@5 | succes@10 | Recall@5 | Elements/dossier |
|---|---|---|---|---|
| 2000 | 0,756 | 0,756 | 0,473 | 2,45 |
| 3500 | 0,948 | 0,948 | 0,653 | 4,93 |
| **5500** | **0,970** | 0,985 | **0,694** | **7,85** |
| 8500 | 0,970 | 1,000 | 0,694 | 13,00 |

**5500 caracteres donnent le meme succes@5 que 8500** pour 7,85 elements au
lieu de 13 — environ 40 % de prompt en moins. Seul `succes@10` cede 1,5 point.
`max_evidence_chars` passe donc de 8500 a 5500.

La marge est etroite : a 2000 caracteres `succes@5` s'effondre a 0,756. Ce
n'est pas un reglage a baisser au juge.

**Precision de methode** : la colonne de latence de la campagne mesure la
**recherche**, qui ne change pas (240-310 ms). Le gain porte sur l'evaluation
du prompt, qui n'est pas mesuree ici ; elle se deduit des debits mesures
(82,8 jetons/s pour le 3B, 23,4 pour le 7B). Le gain est donc **calcule, pas
mesure de bout en bout**, et il faut le lire comme tel.

---

## 4. Ce qui releve de l'utilisateur

| Action | Effet attendu | Cout |
|---|---|---|
| **Redemarrer** | limite de validation 19,8 → ~32 Go ; leve le defaut 16, probablement le 11 | 2 minutes |
| **Virtualisation BIOS** (F10 → System Configuration → Virtualization Technology → Enabled) | Docker, Qdrant serveur, leve le defaut 15 | 10 minutes |

Le registre est deja configure pour le premier point : il ne manque que le
redemarrage. Les deux actions demandent un acces physique a la machine, qu'un
agent n'a pas.

---

## 5. Etat des trois murs

| Mur | Nature reelle | Etat |
|---|---|---|
| Fichier d'echange (defaut 16) | **configuration**, pas materiel | diagnostique ; un redemarrage suffit |
| Coexistence memoire (defaut 11) | **materiel aggrave par la configuration** | plantage supprime ; budget toujours depasse |
| 4 Go de VRAM contre 6 Go de modele | **materiel** | irreductible ; contourne par repartition de couches |

Le logiciel a achete deux choses reelles : **plus aucun plantage** et **40 %
de prompt en moins a qualite identique**. Il ne peut pas acheter le budget.

> **Phase 9 : si, il pouvait.** Le budget est tenu — 33 a 39 s — en supprimant
> la coexistence au lieu de l'amenager : sans branche dense, il n'y a pas
> d'encodeur a faire coexister. Le second mur de ce tableau n'en etait pas un,
> c'etait une consequence d'un choix de configuration que la mesure de la
> phase 6 invitait deja a revoir.

---

## 6. A refaire apres le redemarrage

1. Verifier `Win32_PageFileUsage` : `D:\pagefile.sys` doit apparaitre, et la
   limite de validation avoisiner 32 Go.
2. Rejouer `--warmup` sur le 3B : si la coexistence tient, le chargement sort
   du budget et le §9 redevient atteignable.
3. Rejouer le bras avec reordonnanceur : les 3 erreurs sur 30 devraient
   disparaitre (sans pour autant le rendre souhaitable — il reste 87 fois plus
   lent et moins precis).
4. Reprendre la mesure du taux de citations soutenues, encore non mesure.
