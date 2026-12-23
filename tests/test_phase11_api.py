"""Phase 11 — l'API HTTP du §3.

La feuille de route affirmait « le scenario complet passe par l'API, le tout
en HTTP ✅ » alors qu'aucune ligne de FastAPI n'existait. Ces tests sont ce
qui rend l'affirmation vraie — et ils tournent sans modele, donc en CI.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from maintidoc.api.app import Services, create_app
from maintidoc.contracts import Modality
from maintidoc.security.identity import IdentityError, StaticGroupDirectory

TECH_SAN = "tech-san"
TECH_NRJ = "tech-nrj"


class FakeIssuer:
    """Un jeton qui vaut son porteur. L'important ici est la frontiere, pas
    la cryptographie — `TokenIssuer` est teste en phase 5."""

    def verify(self, token: str, *, now=None) -> dict:
        if not token.startswith("jeton-"):
            raise IdentityError("Jeton invalide")
        return {"sub": token.removeprefix("jeton-")}


@dataclass
class FakeEvidence:
    """Fidele au contrat `Evidence` : `excerpt`, pas `text`.

    La premiere version de ce faux portait `text`. Les seize tests passaient,
    et l'API s'effondrait au premier appel reel sur
    `AttributeError: 'Evidence' object has no attribute 'text'`. Un substitut
    qui s'ecarte du contrat ne teste que lui-meme.
    """

    ref: str
    document_id: str
    page: int
    excerpt: str
    image_uri: str | None = None
    modality: Modality = Modality.TEXT


class FakeBundle:
    def __init__(self, items):
        self.items = items


class FakeResult:
    def __init__(self, items):
        self.bundle = FakeBundle(items)


def _services(**overrides) -> Services:
    def search(question, principal, top_k):
        # L'etancheite reelle est appliquee par le recuperateur ; on la
        # simule ici pour verifier que l'API ne la contourne pas.
        family = "SAN" if "san" in principal.user_id else "UPS"
        return FakeResult([
            FakeEvidence(f"{family}-2000-NOTE:p1:e1", f"{family}-2000-NOTE", 1, "texte")
        ])

    def run_chain(question, principal, equipment, wants_ticket, thread):
        return {"statut": "answered", "reponse": f"reponse a : {question}"}

    base = {
        "issuer": FakeIssuer(),
        "directory": StaticGroupDirectory(
            {TECH_SAN: frozenset({"maintenance_san"}), TECH_NRJ: frozenset({"energie"})}
        ),
        "search": search,
        "run_chain": run_chain,
        "versions": {"app": "1.0"},
    }
    base.update(overrides)
    return Services(**base)


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(_services()))


def _auth(user: str) -> dict:
    return {"Authorization": f"Bearer jeton-{user}"}


# --- identite ----------------------------------------------------------


def test_health_needs_no_token(client):
    assert client.get("/sante").json() == {"etat": "ok"}


def test_every_other_route_refuses_without_a_token(client):
    for method, route in (
        ("post", "/recherche"), ("post", "/questions"),
        ("get", "/questions"), ("get", "/equipements/SAN-LAB-2000/historique"),
    ):
        call = getattr(client, method)
        response = (
            call(route, json={"question": "le voyant ?"})
            if method == "post"
            else call(route)
        )
        assert response.status_code == 401, route
        assert response.headers.get("WWW-Authenticate") == "Bearer"


def test_a_bad_token_is_rejected(client):
    r = client.post("/recherche", json={"question": "le voyant ?"},
                    headers={"Authorization": "Bearer n'importe quoi"})
    assert r.status_code == 401


def test_an_authenticated_user_without_groups_reads_nothing():
    """Il s'authentifie, et ne lit rien.

    Refuser son identite confondrait « je ne sais pas qui tu es » et « je
    sais, et tu n'as aucun droit » — deux situations qui appellent des
    reponses differentes.
    """
    services = _services(directory=StaticGroupDirectory({}))
    captured = {}

    def search(question, principal, top_k):
        captured["groups"] = principal.groups
        return FakeResult([])

    services.search = search
    client = TestClient(create_app(services))
    r = client.post("/recherche", json={"question": "le voyant ?"},
                    headers=_auth("inconnu"))
    assert r.status_code == 200
    assert captured["groups"] == frozenset()
    assert r.json()["preuves"] == []


# --- recherche ---------------------------------------------------------


def test_search_returns_sourced_evidence(client):
    r = client.post("/recherche", json={"question": "le voyant orange ?"},
                    headers=_auth(TECH_SAN))
    assert r.status_code == 200
    preuves = r.json()["preuves"]
    assert preuves and preuves[0]["reference"].startswith("SAN-")
    assert preuves[0]["page"] == 1


def test_the_api_does_not_bypass_access_control(client):
    """Chaque technicien recoit les sources de sa famille, pas celles de l'autre."""
    question = {"question": "le voyant orange ?"}
    san = client.post("/recherche", json=question, headers=_auth(TECH_SAN))
    nrj = client.post("/recherche", json=question, headers=_auth(TECH_NRJ))
    assert san.json()["preuves"][0]["document"].startswith("SAN-")
    assert nrj.json()["preuves"][0]["document"].startswith("UPS-")


def test_an_empty_question_is_refused(client):
    r = client.post("/recherche", json={"question": "a"}, headers=_auth(TECH_SAN))
    assert r.status_code == 422


# --- questions longues -------------------------------------------------


def test_a_question_is_accepted_not_awaited(client):
    """202, pas 200 : le travail est accepte, pas termine.

    La chaine met 33 a 110 s sur cette machine. Bloquer la requete jusqu'au
    bout serait tenir une promesse qu'aucun mandataire ne laisse tenir.
    """
    r = client.post("/questions", json={"question": "le voyant orange ?"},
                    headers=_auth(TECH_SAN))
    assert r.status_code == 202
    body = r.json()
    assert body["suivre"] == f"/questions/{body['id']}"


def test_the_result_can_be_polled(client):
    job = client.post("/questions", json={"question": "le voyant ?"},
                      headers=_auth(TECH_SAN)).json()
    for _ in range(50):
        body = client.get(job["suivre"], headers=_auth(TECH_SAN)).json()
        if body["etat"] == "termine":
            break
        time.sleep(0.05)
    assert body["etat"] == "termine"
    assert body["resultat"]["statut"] == "answered"
    assert "duree_s" in body


def test_a_failing_chain_is_reported_not_swallowed():
    def boom(*args):
        raise RuntimeError("modele indisponible")

    client = TestClient(create_app(_services(run_chain=boom)))
    job = client.post("/questions", json={"question": "le voyant ?"},
                      headers=_auth(TECH_SAN)).json()
    for _ in range(50):
        body = client.get(job["suivre"], headers=_auth(TECH_SAN)).json()
        if body["etat"] in ("termine", "echoue"):
            break
        time.sleep(0.05)
    assert body["etat"] == "echoue"
    assert "modele indisponible" in body["erreur"]


def test_one_user_cannot_read_another_users_job(client):
    """Sans ce filtre, un identifiant de travail suffirait a lire la question
    d'un autre technicien — une fuite laterale contournant tout le controle
    d'acces de la recherche."""
    job = client.post("/questions", json={"question": "secret"},
                      headers=_auth(TECH_SAN)).json()
    r = client.get(job["suivre"], headers=_auth(TECH_NRJ))
    # 404 et non 403 : distinguer les deux revelerait que le travail existe.
    assert r.status_code == 404
    assert client.get("/questions", headers=_auth(TECH_NRJ)).json()["travaux"] == []


# --- approbation --------------------------------------------------------


def test_approval_shows_the_exact_payload_before_any_decision():
    waiting = {"ticket": {"titre": "Remplacer le ventilateur", "equipement": "SAN-LAB-2000"}}
    client = TestClient(create_app(_services(pending=lambda job_id: waiting)))
    job = client.post("/questions", json={"question": "creer un ticket"},
                      headers=_auth(TECH_SAN)).json()
    r = client.get(f"/questions/{job['id']}/approbation", headers=_auth(TECH_SAN))
    assert r.status_code == 200
    assert r.json()["en_attente"]["ticket"]["titre"] == "Remplacer le ventilateur"


def test_a_refusal_creates_nothing():
    decisions = []
    client = TestClient(create_app(_services(
        resume_chain=lambda job_id, ok, motif: (
            decisions.append(ok) or {"statut": "rejected" if not ok else "created"}
        ),
    )))
    job = client.post("/questions", json={"question": "creer un ticket"},
                      headers=_auth(TECH_SAN)).json()
    for _ in range(50):
        if client.get(job["suivre"], headers=_auth(TECH_SAN)).json()["etat"] == "termine":
            break
        time.sleep(0.05)
    r = client.post(f"/questions/{job['id']}/approbation",
                    json={"approuve": False, "motif": "pas maintenant"},
                    headers=_auth(TECH_SAN))
    assert r.json()["resultat"]["statut"] == "rejected"
    assert decisions == [False]


def test_approval_is_unavailable_rather_than_silently_wrong(client):
    """Sans point de reprise, l'API le dit : 501, pas une fausse reussite."""
    job = client.post("/questions", json={"question": "creer un ticket"},
                      headers=_auth(TECH_SAN)).json()
    r = client.get(f"/questions/{job['id']}/approbation", headers=_auth(TECH_SAN))
    assert r.status_code == 501


# --- MCP ----------------------------------------------------------------


def test_history_is_served_and_refusals_surface():
    def history(user_id, equipment_id):
        if user_id != TECH_SAN:
            raise PermissionError("Acces refuse a cet equipement")
        return [{"date": "2026-01-01", "resume": "remplacement disque"}]

    client = TestClient(create_app(_services(history=history)))
    ok = client.get("/equipements/SAN-LAB-2000/historique", headers=_auth(TECH_SAN))
    assert ok.json()["interventions"][0]["resume"] == "remplacement disque"
    no = client.get("/equipements/SAN-LAB-2000/historique", headers=_auth(TECH_NRJ))
    assert no.status_code == 403


def test_the_real_refusal_is_the_one_the_api_catches():
    """Le faux ci-dessus levait `PermissionError` ; le vrai service, non.

    `historique` attrape `PermissionError`. Le service reel levait
    `AccessRefused(ToolError)`, qui n'en heritait pas : le refus traversait
    FastAPI et ressortait en **500**. Le controle d'acces fonctionnait et
    s'annoncait comme une panne du serveur.

    Les 426 tests passaient parce que le faux de `test_history_is_served_and_
    refusals_surface` levait le bon type — un faux qui derive du contrat ne
    teste que lui-meme. Ce test attache le faux a la realite : il porte sur la
    hierarchie d'exceptions du service, pas sur une imitation.
    """
    from maintidoc.mcp_server.service import AccessRefused, ToolError

    assert issubclass(AccessRefused, PermissionError), (
        "l'API attrape PermissionError : AccessRefused doit en heriter, "
        "sinon tout refus d'acces ressort en 500"
    )
    # Et l'appartenance d'origine reste, pour le serveur MCP qui s'en sert.
    assert issubclass(AccessRefused, ToolError)


def test_the_openapi_schema_is_generated(client):
    """Un jury peut ouvrir /docs : la surface est decrite, pas devinee."""
    schema = client.get("/openapi.json").json()
    assert "/questions" in schema["paths"]
    assert "/recherche" in schema["paths"]


def test_the_question_route_refuses_instead_of_accepting_a_doomed_job():
    """202 puis AttributeError : une promesse acceptee puis rompue.

    `POST /questions` soumettait le travail sans verifier qu'un modele de
    generation soit charge. Le graphe appelait alors `answerer.answer(...)`
    sur `None`, et le client recevait 202, une adresse a interroger, puis
    « AttributeError: 'NoneType' object has no attribute 'answer' » — dans la
    configuration **par defaut**, generation desactivee. Constate sur l'API
    reelle, pas en test : travail `dfda40558fee`, etat `echoue`.

    `resume_chain` portait deja la bonne forme — `| None` et un 501 — ce qui
    rendait l'ecart d'autant plus visible une fois cherche.
    """
    from fastapi.testclient import TestClient

    client = TestClient(create_app(_services(run_chain=None)))
    reponse = client.post(
        "/questions",
        json={"question": "Que signifie le voyant orange ?"},
        headers={"Authorization": f"Bearer jeton-{TECH_SAN}"},
    )
    assert reponse.status_code == 501, reponse.text
    assert "recherche" in reponse.json()["detail"], (
        "le refus doit nommer la route qui, elle, fonctionne"
    )
