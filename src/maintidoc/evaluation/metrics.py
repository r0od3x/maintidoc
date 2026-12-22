"""Metriques de recherche : Recall@k, nDCG@k, MRR@k (§10).

## Ce qui compte comme « pertinent »

La verite de terrain du corpus est une **page** : chaque fait de
`eval/datasets/corpus_facts.json` nomme un document et une page, pas un
element. C'est le bon grain ici, et pas seulement par commodite.

Une page de manuel produit une douzaine d'elements — un tableau, deux figures,
le texte OCR d'une figure, deux paragraphes. Compter la pertinence par element
rendrait `Recall@5` **inatteignable par construction** : avec douze elements
pertinents et cinq places, le maximum serait 5/12. La metrique mesurerait alors
la taille des pages, pas la qualite de la recherche.

La pertinence est donc rapportee au couple `(document, page)` : un element
recupere vaut sa page. `Recall@5` repond a « la bonne page est-elle dans les
cinq premiers ? », ce qui est la question qu'un technicien se pose.

## Gains binaires

Une page est pertinente ou ne l'est pas ; il n'y a pas de gradation de
pertinence dans ce corpus. `nDCG` utilise donc des gains binaires, et son
denominateur ideal est celui d'un classement ou toutes les pages pertinentes
occupent les premieres places.
"""

from __future__ import annotations

import math
from collections.abc import Sequence


def page_of(ref: str) -> str:
    """`SAN-2000-MANU:p2:p02_table_01` -> `SAN-2000-MANU:p2`.

    Les references sans partie page sont rendues telles quelles : mieux vaut
    une comparaison qui echoue visiblement qu'une troncature silencieuse.
    """
    parts = ref.split(":")
    return ":".join(parts[:2]) if len(parts) >= 2 else ref


def _pages_in_top(refs: Sequence[str], k: int) -> list[str]:
    """Les pages des `k` premiers **elements**, dans l'ordre, sans repetition.

    L'ordre des deux operations compte, et une premiere version les avait
    inversees : dedupliquer avant de tronquer revenait a garder « les k
    premieres pages distinctes », donc a regarder au-dela du k-ieme element des
    que plusieurs elements partageaient une page. Un systeme rendant cinq
    mauvais elements d'une meme page, puis la bonne page au sixieme, obtenait
    `Recall@5 = 1.0` — alors que personne ne voit ce sixieme element.

    Le dossier de preuves a `k` places d'**elements** : c'est donc sur les
    elements qu'on tronque, et la page n'intervient que pour juger de la
    pertinence.
    """
    seen: list[str] = []
    for ref in refs[:k]:
        page = page_of(ref)
        if page not in seen:
            seen.append(page)
    return seen


def recall_at_k(retrieved: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """Part des pages pertinentes presentes dans les k premieres."""
    if not relevant:
        return 0.0
    wanted = {page_of(r) for r in relevant}
    found = set(_pages_in_top(retrieved, k))
    return len(wanted & found) / len(wanted)


def precision_at_k(retrieved: Sequence[str], relevant: Sequence[str], k: int) -> float:
    if k <= 0:
        return 0.0
    wanted = {page_of(r) for r in relevant}
    top = _pages_in_top(retrieved, k)
    if not top:
        return 0.0
    return sum(1 for page in top if page in wanted) / len(top)


def success_at_k(retrieved: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """1.0 si **au moins une** page pertinente figure dans les `k` premiers.

    Le corpus documente chaque fait dans deux ou trois documents (manuel,
    alarmes, note) avec la *meme* phrase de reponse. Ces pages sont donc
    interchangeables : en trouver une satisfait entierement le besoin.

    `recall_at_k` divise par le nombre de pages pertinentes et plafonne donc a
    1/3 quand le systeme remonte une seule des trois pages equivalentes — une
    reussite complete notee comme un echec aux deux tiers. Les deux mesures
    sont publiees : le rappel pour la conformite au §10, la reussite pour ce
    que vit l'utilisateur.
    """
    if not relevant:
        return 0.0
    wanted = {page_of(r) for r in relevant}
    return 1.0 if any(page_of(r) in wanted for r in retrieved[:k]) else 0.0


def mrr_at_k(retrieved: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """Inverse du rang de la premiere page pertinente, 0 si aucune dans les k."""
    wanted = {page_of(r) for r in relevant}
    for position, ref in enumerate(retrieved[:k], start=1):
        if page_of(ref) in wanted:
            return 1.0 / position
    return 0.0


def ndcg_at_k(retrieved: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """nDCG a gains binaires.

    L'ideal place toutes les pages pertinentes en tete ; il est plafonne a k,
    faute de quoi un scenario ayant plus de pages pertinentes que de places
    serait penalise pour une raison qui ne tient pas au classement.
    """
    wanted = {page_of(r) for r in relevant}
    if not wanted:
        return 0.0
    # Une page n'est creditee qu'une fois : cinq elements de la bonne page ne
    # valent pas cinq pages trouvees, et sans cela le DCG depasserait l'ideal.
    credited: set[str] = set()
    gains: list[float] = []
    for ref in retrieved[:k]:
        page = page_of(ref)
        hit = page in wanted and page not in credited
        if hit:
            credited.add(page)
        gains.append(1.0 if hit else 0.0)
    dcg = sum(g / math.log2(i + 2) for i, g in enumerate(gains))
    ideal_count = min(len(wanted), k)
    idcg = sum(1.0 / math.log2(i + 2) for i in range(ideal_count))
    return dcg / idcg if idcg else 0.0


def percentile(values: Sequence[float], share: float) -> float:
    """Percentile par interpolation lineaire, comme `numpy.percentile`.

    Ecrit a la main pour que `p95` ne depende pas de numpy dans un module que
    l'on veut pouvoir lire d'un coup — et pour que la convention soit visible
    plutot que supposee.
    """
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = share * (len(ordered) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return float(ordered[int(position)])
    return float(
        ordered[low] + (ordered[high] - ordered[low]) * (position - low)
    )


def p95(values: Sequence[float]) -> float:
    return percentile(values, 0.95)
