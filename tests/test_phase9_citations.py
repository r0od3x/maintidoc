"""Phase 9 — defaut 18 : la reference complete recopiee dans `document_id`.

Trouve en executant la chaine complete, pas en la lisant. Le modele 3B a rendu
une reponse juste, sourcee sur six elements du bon equipement, et la
verification a rejete les six citations comme « non recuperee ou inventee ».
La cause n'etait ni le modele ni la verification : `document_id` contenait la
reference entiere, et `Citation.ref` la reconstruisait donc en double
(`SAN-2000-NOTE:p1:p01_text_01:p1:p01_text_01`).

Le prompt interdisait deja ce comportement avec un exemple explicite. Ces
tests existent parce que cette interdiction n'a pas suffi.
"""

from __future__ import annotations

from maintidoc.contracts.answer import Citation

GOOD = {"document_id": "SAN-2000-NOTE", "page": 1, "element_id": "p01_text_01"}


def test_a_well_formed_citation_is_untouched():
    assert Citation(**GOOD).ref == "SAN-2000-NOTE:p1:p01_text_01"


def test_a_pasted_ref_is_split_back_apart():
    """La forme exacte rendue par le 3B le 22/12."""
    citation = Citation(
        document_id="SAN-2000-NOTE:p1:p01_text_01", page=1, element_id="p01_text_01"
    )
    assert citation.document_id == "SAN-2000-NOTE"
    assert citation.page == 1
    assert citation.element_id == "p01_text_01"
    # La propriete qui comptait : plus de doublement.
    assert citation.ref == "SAN-2000-NOTE:p1:p01_text_01"


def test_the_pasted_ref_wins_over_disagreeing_fields():
    """La reference est recopiee d'un bloc ; les champs separes sont l'erreur.

    Si les deux se contredisent, on retient la reference, puis la
    verification tranche en la confrontant au dossier de preuves.
    """
    citation = Citation(
        document_id="SAN-2000-MANU:p2:p02_text_01", page=9, element_id="faux"
    )
    assert citation.ref == "SAN-2000-MANU:p2:p02_text_01"


def test_recovery_authenticates_nothing():
    """Normaliser la forme n'est pas valider la source.

    Une reference bien formee mais absente du corpus reste une reference
    bien formee : c'est la verification structurelle, et non ce validateur,
    qui doit la rejeter. Ce test fixe la frontiere pour que personne ne
    prenne ce rattrapage pour un controle de securite.
    """
    citation = Citation(
        document_id="DOC-INVENTE:p7:p07_text_99", page=7, element_id="p07_text_99"
    )
    assert citation.ref == "DOC-INVENTE:p7:p07_text_99"


def test_an_unparsable_document_id_is_not_guessed():
    """« : » sans forme de reference n'est pas devine, il est laisse tel quel.

    Attente corrigee : j'avais ecrit ce test en supposant un refus a la
    validation. Il n'y en a pas, et c'est le bon comportement. `document_id`
    n'interdit pas « : », donc la citation se construit, produit une
    reference manifestement malformee, et la verification structurelle la
    rejette comme non retrouvee.

    Refuser ici ferait echouer AnswerV1 **en entier** : une seule citation
    bancale emporterait une reponse par ailleurs juste et bien sourcee. La
    degradation choisie est plus fine — on signale la citation fautive, on
    garde le reste.
    """
    citation = Citation(
        document_id="SAN-2000:bavardage", page=1, element_id="p01_text_01"
    )
    assert citation.document_id == "SAN-2000:bavardage"
    assert citation.ref == "SAN-2000:bavardage:p1:p01_text_01"


# --- defaut 19 : la question de clarification perdue a l'affichage --------


def test_a_clarification_request_carries_its_question():
    """Demander une precision sans dire laquelle n'aide personne.

    Le contrat impose une `clarification_question` non vide pour ce statut ;
    `finish()` ecrasait pourtant le detail par "". La question etait donc
    produite, validee, puis jetee juste avant d'etre lue.
    """
    from maintidoc.agent.graph import MaintiDocGraph
    from maintidoc.contracts import AnswerStatus, AnswerV1

    answer = AnswerV1(
        status=AnswerStatus.NEEDS_CLARIFICATION,
        answer="Le voyant orange fixe signale un avertissement thermique.",
        citations=[],
        uncertainties=[],
        clarification_question="De quel modele de baie SAN s'agit-il ?",
        proposed_action=None,
    )
    state = {"answer": answer}
    MaintiDocGraph.finish(state)  # type: ignore[arg-type]
    assert state["outcome"]["status"] == "needs_clarification"
    assert state["outcome"]["detail"] == "De quel modele de baie SAN s'agit-il ?"
