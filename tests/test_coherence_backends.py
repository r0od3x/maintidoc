"""Defaut 7 : la divergence de backend scindait le corpus en silence.

Les trois cas que la comparaison doit distinguer, plus celui qui a motive
qu'elle porte sur les versions et non sur un decompte.
"""

from __future__ import annotations

from maintidoc.retrieval.coherence import Divergence, compare, signature


def test_two_identical_states_are_coherent() -> None:
    etat = {"SAN-R240-MANU": "v1", "UPS-R1500-NOTE": "v1"}
    divergence = compare(etat, dict(etat))
    assert divergence.coherent
    assert divergence.motif() == ""


def test_a_document_absent_from_the_index_is_reported() -> None:
    divergence = compare({"A": "v1", "B": "v1"}, {"A": "v1"})
    assert divergence.manquants == ("B",)
    assert not divergence.coherent
    assert "absent(s) de l'index" in divergence.motif()


def test_a_document_indexed_without_a_source_is_reported() -> None:
    divergence = compare({"A": "v1"}, {"A": "v1", "FANTOME": "v1"})
    assert divergence.orphelins == ("FANTOME",)
    assert "indexe(s) sans source" in divergence.motif()


def test_the_count_stays_equal_when_the_corpus_is_regenerated() -> None:
    """Le cas qui justifie de comparer les versions.

    Un corpus regenere garde le meme nombre de documents et les memes
    identifiants : un garde-fou fonde sur `count()` n'aurait rien vu, et c'est
    pourtant la divergence la plus probable sur ce poste.
    """
    disque = {"A": "v2", "B": "v2"}
    index = {"A": "v1", "B": "v1"}
    assert len(disque) == len(index)

    divergence = compare(disque, index)
    assert divergence.perimes == ("A", "B")
    assert not divergence.coherent
    assert "a une autre version" in divergence.motif()


def test_the_reason_names_examples_so_the_log_is_actionable() -> None:
    divergence = compare({f"DOC-{i}": "v2" for i in range(5)},
                         {f"DOC-{i}": "v1" for i in range(5)})
    motif = divergence.motif()
    assert "DOC-0" in motif
    assert motif.count("DOC-") == 3, "trois exemples au plus, pas la liste entiere"


def test_an_empty_divergence_is_the_default_so_readiness_stays_silent() -> None:
    assert Divergence().coherent


def test_the_versions_are_really_read_back_from_an_index() -> None:
    """La comparaison est pure ; sa source ne l'est pas.

    Deux gardes de la journee sont passees au vert alors que le defaut etait
    present, parce qu'elles testaient la decision sans jamais toucher ce qui
    la nourrit. Ici l'index est reel — en memoire, sans verrou ni modele — et
    les versions sont relues depuis les charges utiles.
    """
    import numpy as np

    from maintidoc.retrieval import Space, VectorStore

    store = VectorStore.memory()
    store.ensure_collection(Space.TEXT, 4)
    refs = [("SAN-R240-MANU", "v2"), ("UPS-R1500-NOTE", "v1")]
    store.upsert(
        Space.TEXT,
        np.ones((2, 4), dtype=np.float32),
        [
            {
                "ref": f"{doc}:p1:e1",
                "document_id": doc,
                "document_version": version,
            }
            for doc, version in refs
        ],
    )

    releve = store.indexed_documents(Space.TEXT)
    assert releve == {
        "SAN-R240-MANU": signature("v2", []),
        "UPS-R1500-NOTE": signature("v1", []),
    }

    # Le disque a avance d'une version : la divergence doit sortir.
    divergence = compare(
        {
            "SAN-R240-MANU": signature("v3", []),
            "UPS-R1500-NOTE": signature("v1", []),
        },
        releve,
    )
    assert divergence.perimes == ("SAN-R240-MANU",)
    store.close()


def test_a_changed_access_list_diverges_even_at_an_identical_version() -> None:
    """Le cas qui a motive d'elargir la signature, mesure sur ce poste.

    Retirer le groupe parapluie du corpus (defaut 14) a change les listes
    d'acces de 32 documents **sans toucher a `document_version`**. Une
    comparaison limitee aux versions se serait tue, et l'index aurait continue
    a servir les anciennes permissions — plus larges. C'est le cas ou se taire
    coute le plus cher.
    """
    ancien = {"SAN-2000-MANU": signature("1.0", ["maintenance", "maintenance_san"])}
    nouveau = {
        "SAN-2000-MANU": signature(
            "1.0", ["maintenance_san", "responsable_maintenance"]
        )
    }
    assert ancien != nouveau
    divergence = compare(nouveau, ancien)
    assert divergence.perimes == ("SAN-2000-MANU",)
    assert not divergence.coherent


def test_the_order_of_groups_is_not_a_divergence() -> None:
    assert signature("1.0", ["b", "a"]) == signature("1.0", ["a", "b"])


def test_an_absent_collection_reads_as_empty_not_as_a_crash() -> None:
    from maintidoc.retrieval import Space, VectorStore

    store = VectorStore.memory()
    assert store.indexed_documents(Space.TEXT) == {}
    store.close()
