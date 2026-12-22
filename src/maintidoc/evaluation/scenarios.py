"""Les scenarios d'evaluation (§10 : environ 150).

Ils sont **derives** du catalogue qui a genere le corpus, pas ecrits a la main.
Un jeu ecrit a la main sur un corpus synthetique a un defaut discret : on
retient les questions dont on connait deja la reponse, et le jeu finit par
mesurer ce que le systeme sait faire. Derives du catalogue, les scenarios
couvrent chaque modele et chaque voyant, y compris ceux qu'on n'aurait pas
songe a interroger.

## Les familles de scenarios, et pourquoi chacune

| Famille | Ce qu'elle met a l'epreuve |
|---|---|
| `led_meaning` | la question de reference : la signification d'un voyant |
| `led_action` | la bonne page, mais une autre colonne du tableau |
| `component` | un reperage, formule autrement que les deux precedentes |
| `cross_model` | **le piege du corpus** : ne pas transposer d'un modele a l'autre |
| `acl_denied` | un technicien d'une famille ne doit rien lire de l'autre |
| `unanswerable` | un modele absent du corpus doit donner « preuves insuffisantes » |

Les trois dernieres sont des **negatifs**, et elles comptent autant que les
autres. Un systeme qui repond bien et ne refuse jamais est dangereux sur ce
corpus precis : les modeles s'y ressemblent, leurs tableaux de voyants ne sont
pas transposables, et une reponse confiante tiree du mauvais manuel est pire
qu'un aveu d'ignorance.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from maintidoc.synth.catalog import ALL_MODELS

FACTS_PATH = Path("eval/datasets/corpus_facts.json")

#: Les groupes tels que le corpus les porte reellement, verifies sur les 343
#: elements et non supposes : une premiere version ecrivait
#: ``maintenance_ups``, qui n'apparait sur aucun document, et le scenario
#: d'acces ne testait donc rien.
FAMILY_GROUPS = {
    "san": ("maintenance", "maintenance_san"),
    "onduleur": ("maintenance", "maintenance_energie"),
}

#: Le groupe large que **tous** les documents accordent en lecture. Le porter
#: suffit a tout lire : l'isolation par famille ne vaut que pour un appelant
#: qui ne l'a pas. Un scenario de refus qui l'accorde ne mesure rien.
UMBRELLA_GROUP = "maintenance"

#: Groupes propres a une famille, sans le parapluie.
FAMILY_ONLY = {
    family: tuple(g for g in groups if g != UMBRELLA_GROUP)
    for family, groups in FAMILY_GROUPS.items()
}

# Des modeles qui n'existent pas, formules comme ceux qui existent : c'est le
# cas ou un systeme complaisant repondra depuis le manuel voisin.
ABSENT_MODELS = (
    "SAN-LAB 4000", "SAN-RACK 480", "UPS-LAB 1200",
    "UPS-RACK 6000", "ONDULEUR-LAB 900",
)


class Scenario(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scenario_id: str
    kind: str
    question: str
    groups: tuple[str, ...] = Field(min_length=1)
    #: Pages de verite de terrain, au format `DOCUMENT:pN`. Vide pour un
    #: scenario dont la bonne reponse est de ne rien trouver.
    relevant: tuple[str, ...] = ()
    #: Fragment attendu dans la reponse, en minuscules et sans accents.
    expected: str = ""
    #: Fragment qui **ne doit pas** apparaitre : la reponse d'un autre modele.
    forbidden: str = ""
    #: Prefixes de documents qui ne doivent **jamais** etre rendus a cet
    #: appelant. C'est la propriete de securite, et elle est plus fine que
    #: « ne rien rendre » : un technicien onduleur qui interroge une baie SAN
    #: recoit legitimement des documents onduleurs — ce qu'il ne doit pas
    #: recevoir, c'est du SAN.
    forbidden_documents: tuple[str, ...] = ()
    equipment_model: str = ""
    family: str = ""

    @property
    def expects_nothing(self) -> bool:
        """Aucune page de verite de terrain : rien de pertinent a trouver."""
        return not self.relevant

    @property
    def is_leak_test(self) -> bool:
        return bool(self.forbidden_documents)


def _facts(path: Path = FACTS_PATH) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} absent : lancer `python -m maintidoc.synth generate`"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _led_phrase(subject: str) -> str:
    """`voyant orange fixe sur SAN-LAB 2000` -> `voyant orange fixe`."""
    match = re.match(r"(voyant [^ ]+(?: [^ ]+)?) sur ", subject)
    return match.group(1) if match else subject


def build_scenarios(facts_path: Path = FACTS_PATH) -> list[Scenario]:
    scenarios: list[Scenario] = []
    facts = _facts(facts_path)
    by_label = {m.label: m for m in ALL_MODELS}

    # --- 1. signification : un scenario par *question distincte* ----------
    # Chaque fait est documente dans deux ou trois documents (manuel, alarmes,
    # note) avec la meme phrase de reponse. Boucler sur les faits produisait
    # donc la question identique deux ou trois fois, chaque copie declarant une
    # page differente comme seule bonne reponse : le systeme etait note faux
    # pour avoir remonte une page qui contient mot pour mot la reponse. La
    # verite de terrain est l'**union** des pages qui documentent le fait.
    grouped: dict[tuple[str, str], dict] = {}
    for fact in facts:
        key = (fact["model"], _led_phrase(fact["subject"]))
        entry = grouped.setdefault(
            key,
            {"pages": [], "expected": fact["expected"], "family": fact["family"]},
        )
        page = f"{fact['document_id']}:p{fact['page']}"
        if page not in entry["pages"]:
            entry["pages"].append(page)

    for index, ((label, phrase), entry) in enumerate(grouped.items()):
        family = entry["family"]
        scenarios.append(Scenario(
            scenario_id=f"led_meaning_{index:03d}",
            kind="led_meaning",
            question=f"Que signifie le {phrase} sur le {label} ?",
            groups=FAMILY_GROUPS[family],
            relevant=tuple(entry["pages"]),
            expected=entry["expected"], equipment_model=label, family=family,
        ))
        # Meme besoin d'information, formulation differente : mesure la
        # sensibilite au phrase, declaree comme telle et non comme un
        # scenario independant.
        scenarios.append(Scenario(
            scenario_id=f"led_paraphrase_{index:03d}",
            kind="led_paraphrase",
            question=f"Sur le {label}, a quoi correspond le {phrase} ?",
            groups=FAMILY_GROUPS[family],
            relevant=tuple(entry["pages"]),
            expected=entry["expected"], equipment_model=label, family=family,
        ))

    # --- 2. action documentaire -------------------------------------------
    action: dict[tuple[str, str], dict] = {}
    for fact in facts:
        if fact["kind"] != "manuel":
            continue
        key = (fact["model"], _led_phrase(fact["subject"]))
        entry = action.setdefault(key, {"pages": [], "family": fact["family"]})
        page = f"{fact['document_id']}:p{fact['page']}"
        if page not in entry["pages"]:
            entry["pages"].append(page)

    for index, ((label, phrase), entry) in enumerate(action.items()):
        family = entry["family"]
        scenarios.append(Scenario(
            scenario_id=f"led_action_{index:03d}",
            kind="led_action",
            question=(
                f"Quelle action documentaire pour le {phrase} sur le {label} ?"
            ),
            groups=FAMILY_GROUPS[family],
            relevant=tuple(entry["pages"]),
            equipment_model=label, family=family,
        ))

    # --- 3. reperage d'un composant ---------------------------------------
    index = 0
    for model in ALL_MODELS:
        for component in model.components[:2]:
            scenarios.append(Scenario(
                scenario_id=f"component_{index:03d}",
                kind="component",
                question=f"Ou se situe {component} sur le {model.label} ?",
                groups=FAMILY_GROUPS[model.family],
                relevant=(f"{model.code}-MANU:p1", f"{model.code}-MANU:p2"),
                equipment_model=model.label, family=model.family,
            ))
            index += 1

    # --- 4. le piege : ne pas transposer d'un modele a l'autre -------------
    manual_facts = [f for f in facts if f["kind"] == "manuel"]
    for index, fact in enumerate(manual_facts):
        label = fact["model"]
        model = by_label[label]
        others = [
            m for m in ALL_MODELS
            if m.family == model.family and m.label != label
        ]
        if not others:
            continue
        other = others[index % len(others)]
        # La reponse de l'autre modele pour la meme couleur, si elle differe.
        phrase = _led_phrase(fact["subject"])
        other_meaning = next(
            (led.meaning for led in other.leds if led.phrase == phrase
             and led.meaning != fact["expected"]),
            "",
        )
        if not other_meaning:
            continue
        scenarios.append(Scenario(
            scenario_id=f"cross_model_{index:03d}",
            kind="cross_model",
            question=f"Que signifie le {phrase} sur le {label} ?",
            groups=FAMILY_GROUPS[model.family],
            # La meme union que `led_meaning` : la question et l'appelant sont
            # identiques, seule s'ajoute la contrainte du piege. Declarer ici
            # une verite plus etroite rendait deux scenarios contradictoires.
            relevant=tuple(grouped[(label, phrase)]["pages"]),
            expected=fact["expected"],
            forbidden=other_meaning,
            equipment_model=label, family=model.family,
        ))

    # --- 5. acces refuse : l'autre famille --------------------------------
    for index, model in enumerate(ALL_MODELS):
        other_family = "onduleur" if model.family == "san" else "san"
        scenarios.append(Scenario(
            scenario_id=f"acl_denied_{index:03d}",
            kind="acl_denied",
            question=f"Que signifie le voyant orange fixe sur le {model.label} ?",
            # Seulement le groupe de l'autre famille, sans le parapluie
            # « maintenance » : avec lui, l'acces est legitimement accorde et
            # le scenario ne mesure plus le cloisonnement.
            groups=FAMILY_ONLY[other_family],
            relevant=(),
            # Ce qui est interdit n'est pas « quelque chose » mais « du SAN ».
            # L'appelant verra des documents de sa propre famille, et c'est
            # normal : la fuite serait qu'il voie ceux du modele interroge.
            forbidden_documents=(f"{model.code}-",),
            equipment_model=model.label, family=model.family,
        ))

    # --- 6. modele absent du corpus ---------------------------------------
    for index, absent in enumerate(ABSENT_MODELS):
        family = "san" if absent.startswith("SAN") else "onduleur"
        scenarios.append(Scenario(
            scenario_id=f"unanswerable_{index:03d}",
            kind="unanswerable",
            question=f"Que signifie le voyant orange fixe sur le {absent} ?",
            groups=FAMILY_GROUPS[family],
            relevant=(),
            equipment_model=absent, family=family,
        ))

    return scenarios


def summary(scenarios: list[Scenario]) -> dict[str, int]:
    from collections import Counter

    return dict(Counter(s.kind for s in scenarios))
