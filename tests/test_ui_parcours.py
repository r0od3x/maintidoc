"""L'interface, exercee de bout en bout — ce qui etait reputé impossible.

Trois defauts de l'interface ont traverse 385 tests verts et n'ont ete trouves
que parce que quelqu'un a clique : `item.text` au lieu de `excerpt`,
`StaticGroupDirectory()` sans son `mapping`, `suspicion.suspicious` au lieu de
`suspected`. La raison invoquee a chaque fois : « Streamlit ne se teste pas
sans navigateur. »

C'etait faux. `streamlit.testing.v1.AppTest` execute reellement le script,
rend les widgets et permet de cliquer. Ce qui manquait n'etait pas l'outil,
c'etait l'index : en mode fichier, le second `at.run()` rouvre le magasin de
vecteurs et se heurte au verrou — `st.cache_resource` ne survit pas au
re-lancement d'AppTest. Avec Qdrant **en mode serveur**, le parcours complet
passe.

Autrement dit, le defaut 15 (index verrouille a un seul processus) ne coutait
pas seulement la demonstration multiposte : il coutait la testabilite de
l'interface, et donc les trois defauts ci-dessus.

Ces tests exigent le serveur Qdrant peuple : ils portent le marqueur `infra`
et sont ignores par defaut. Les lancer avec :

    docker compose up -d qdrant
    MAINTIDOC_QDRANT_LOCAL=false MAINTIDOC_QDRANT_URL=http://127.0.0.1:6333 \\
      uv run pytest tests/test_ui_parcours.py -m infra
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.infra

#: Chemin absolu : `AppTest.from_file` resout un chemin relatif **par rapport
#: au fichier appelant**, donc `tests/src/maintidoc/ui/app.py` depuis ici.
APP = str(Path(__file__).resolve().parents[1] / "src" / "maintidoc" / "ui" / "app.py")
QUESTION = "Que signifie le voyant orange fixe sur le SAN-RACK 240 ?"


def _token(user: str) -> str:
    from maintidoc.config import get_settings
    from maintidoc.security.identity import TokenIssuer

    secret = get_settings().jwt_secret.get_secret_value()
    return TokenIssuer(secret).issue(user)


def _app():
    from streamlit.testing.v1 import AppTest

    if os.environ.get("MAINTIDOC_QDRANT_LOCAL", "").lower() not in ("false", "0"):
        pytest.skip(
            "exige Qdrant en mode serveur : en mode fichier, le second "
            "re-lancement d'AppTest se heurte au verrou du magasin"
        )
    return AppTest.from_file(APP, default_timeout=480)


#: Une reference de preuve porte toujours un document, une page et un element :
#: `SAN-R240-NOTE:p1:p01_text_01`. Chercher le seul code `SAN-R240` dans la
#: page ne prouve rien — l'onglet Mesures affiche « Equipement reconnu :
#: SAN-R240 » pour **quiconque** pose une question nommant ce modele, sans
#: qu'aucun document ne soit remonte. La premiere version de ce test echouait
#: sur cette ligne-la et aurait, symetriquement, reussi avec zero preuve.
REFERENCE = re.compile(r"\b([A-Z]+-[A-Z0-9]+-[A-Z]+):p\d+:")


def _references(page: str) -> set[str]:
    return set(REFERENCE.findall(page))


def _search(at, user: str) -> str:
    """Coller un jeton, couper toutes les branches lourdes, chercher."""
    at.run()
    at.text_area[0].set_value(_token(user))
    for box in at.checkbox:
        # Lexical seul : la generation demande le modele, et le dense ne tient
        # pas a cote de lui sur cette machine.
        box.set_value(False)
    at.text_input[0].set_value(QUESTION)
    at.button[0].click()
    at.run()
    assert not at.exception, at.exception[0].message
    assert not at.error, [e.value for e in at.error]
    return " ".join(m.value for m in at.markdown)


def test_the_whole_page_renders_for_a_verified_identity():
    """Les quatre onglets, l'identite, la reference **et son extrait**.

    L'extrait est le point : `item.text` n'existe pas sur `Evidence`, le
    contrat dit `excerpt`. L'onglet Preuves n'avait jamais affiche un seul
    extrait, et rien ne le signalait.
    """
    at = _app()
    page = _search(at, "tech-san")

    assert len(at.tabs) == 4, f"onglets rendus : {len(at.tabs)}"
    assert "tech-san" in page, "l'identite resolue n'apparait pas"
    refs = _references(page)
    assert refs, "aucune reference de preuve rendue"
    assert any(r.startswith("SAN-R240") for r in refs), (
        f"la reference attendue n'est pas remontee ; rendues : {sorted(refs)}"
    )
    assert "micrologiciel" in page, (
        "l'extrait n'est pas rendu — c'est exactement le defaut `item.text`"
    )


def test_two_identities_see_different_evidence():
    """Le §14.6, dans l'interface et non seulement en ligne de commande.

    `SAN-R240` n'accorde pas le groupe parapluie `maintenance` (defaut 14) :
    c'est le seul equipement sur lequel l'isolation se demontre en mode jeton,
    ou l'appelant ne choisit pas ses propres groupes.
    """
    page_san = _search(_app(), "tech-san")
    assert any(r.startswith("SAN-R240") for r in _references(page_san))

    at = _app()
    at.run()
    at.text_area[0].set_value(_token("tech-nrj"))
    for box in at.checkbox:
        box.set_value(False)
    at.text_input[0].set_value(QUESTION)
    at.button[0].click()
    at.run()
    assert not at.exception, at.exception[0].message
    page_nrj = " ".join(m.value for m in at.markdown)

    assert "tech-nrj" in page_nrj
    leaked = {r for r in _references(page_nrj) if r.startswith("SAN-R240")}
    assert not leaked, f"fuite : le technicien energie voit {sorted(leaked)}"


def test_an_empty_token_is_refused_without_crashing():
    """Le mode jeton est le defaut, et il refuse plutot que de planter.

    `StaticGroupDirectory()` sans `mapping` levait TypeError et emportait la
    page entiere des qu'on collait un jeton. Ici : un message, pas une trace.
    """
    at = _app()
    at.run()
    at.text_input[0].set_value(QUESTION)
    at.button[0].click()
    at.run()
    assert not at.exception, at.exception[0].message
    assert at.error, "un jeton vide devrait produire un message d'erreur"
    assert "identite" in at.error[0].value.lower()
