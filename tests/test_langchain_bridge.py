"""LangChain pour le prompting, la validation et la recuperation (§6).

Trois proprietes, chacune deja tenue avant LangChain, et qui ne doivent pas
etre perdues en passant par lui :

* le prompt rendu est **identique a l'octet** a celui de `string.Template` ;
* une reponse **tronquee** est refusee — la ou `PydanticOutputParser` la
  repare et la valide (mesure, fixee ci-dessous) ;
* la recuperation reste liee a l'identite, et chaque document porte sa
  reference citable.

Et une quatrieme, sans laquelle les trois autres seraient decoratives : la
chaine reelle passe **effectivement** par ces composants.
"""

from __future__ import annotations

import json
from string import Template

import pytest
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever

import maintidoc.langchain_bridge as bridge
from maintidoc.contracts import AnswerV1
from maintidoc.generation.answering import MalformedAnswer
from maintidoc.generation.prompting import (
    prepare_answer_prompt,
    prepare_evidence_check_prompt,
)
from maintidoc.langchain_bridge import (
    AnswerV1Parser,
    EvidenceRetriever,
    render_messages,
    to_chat_prompt,
)
from maintidoc.prompts import load_all, load_prompt
from test_phase7 import CITE, TECH, THERMAL, FakeRetriever, _answer_json, _answerer, _bundle

# Des valeurs qui cassent un rendu naif : accolades (tableaux, JSON), dollar.
HOSTILE = '{"cle": 1} | {a} ${b} $c $$ }{'
TRONQUEE = (
    '{"status":"insufficient_evidence","answer":"Le voyant orange fixe signale un avertis",'
    '"citations":[],"uncertainties":["a"],"clarification_question":null,'
    '"proposed_action":null'
)


@pytest.mark.parametrize("name", sorted(load_all()))
def test_le_rendu_langchain_est_identique_a_l_octet(name):
    template = load_prompt(name)
    champs = [
        m.group("named") or m.group("braced")
        for m in Template.pattern.finditer(template.user)
        if m.group("named") or m.group("braced")
    ]
    values = {champ: f"{champ}::{HOSTILE}" for champ in champs}
    system, user = render_messages(template, **values)
    assert user == template.render_user(**values)
    assert system == template.system
    assert isinstance(to_chat_prompt(template), ChatPromptTemplate)


def test_un_emplacement_sans_valeur_leve():
    with pytest.raises(KeyError):
        render_messages(load_prompt("answer"), question="q")


def test_le_prompt_de_reponse_reel_est_rendu_par_langchain(monkeypatch):
    appels = []
    original = bridge.render_messages

    def espion(template, **values):
        appels.append(template.name)
        return original(template, **values)

    monkeypatch.setattr(bridge, "render_messages", espion)
    prepared = prepare_answer_prompt(_bundle())
    prepare_evidence_check_prompt("affirmation", "SAN-2000-MANU:p2:p02_text_01", HOSTILE)
    assert appels == ["answer", "evidence_check"]
    # Et le texte est celui qu'aurait produit l'ancien rendu.
    template = load_prompt("answer")
    assert prepared.request.system == template.system
    assert THERMAL in prepared.request.user


def test_l_analyseur_de_langchain_repare_une_reponse_tronquee():
    """La mesure qui justifie l'analyseur strict. Si LangChain cessait de
    reparer, ce test le dirait, et l'argument de la soutenance serait a revoir."""
    reparee = PydanticOutputParser(pydantic_object=AnswerV1).parse(TRONQUEE)
    assert reparee.answer.endswith("avertis")


def test_l_analyseur_de_maintidoc_refuse_une_reponse_tronquee():
    with pytest.raises(MalformedAnswer):
        AnswerV1Parser().parse(TRONQUEE)


def test_l_analyseur_est_un_composant_langchain_qui_valide():
    parser = AnswerV1Parser()
    texte = _answer_json(THERMAL, CITE)
    assert parser.invoke(texte).status.value == "answered"
    assert parser.parse(f"```json\n{texte}\n```").answer == THERMAL
    with pytest.raises(MalformedAnswer):
        parser.parse(json.dumps({"status": "answered"}))


def test_la_chaine_reelle_valide_par_l_analyseur_langchain(monkeypatch):
    appels = []
    original = AnswerV1Parser.parse

    def espion(self, text):
        appels.append(len(text))
        return original(self, text)

    monkeypatch.setattr(AnswerV1Parser, "parse", espion)
    resultat = _answerer(_answer_json(THERMAL, CITE)).answer(_bundle())
    assert appels, "Answerer n'est pas passe par AnswerV1Parser"
    assert resultat.answer.status.value == "answered"


class _RetrieverEspion(FakeRetriever):
    def __init__(self) -> None:
        super().__init__()
        self.principaux = []

    def retrieve(self, question, principal, **kwargs):
        self.principaux.append(principal)
        return super().retrieve(question, principal, **kwargs)


def test_la_recuperation_langchain_garde_l_identite_et_les_references():
    interne = _RetrieverEspion()
    retriever = EvidenceRetriever(retriever=interne, principal=TECH, top_k=4)
    assert isinstance(retriever, BaseRetriever)
    documents = retriever.invoke("Que signifie le voyant orange fixe ?")
    assert interne.principaux == [TECH]
    assert [d.metadata["ref"] for d in documents] == ["SAN-2000-MANU:p2:p02_text_01"]
    assert documents[0].page_content == THERMAL
    assert documents[0].metadata["page"] == 2
