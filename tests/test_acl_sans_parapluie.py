"""Defaut 14 : `maintenance` etait un parapluie accorde par tous les documents.

Le filtre d'acces appliquait correctement une liste d'acces trop permissive :
l'etancheite mesuree a 1,000 l'etait sur des appelants a qui l'on avait retire
le parapluie a la main (`FAMILY_ONLY`), alors que l'annuaire l'accorde a tout
technicien. Le cloisonnement tenait donc en ligne de commande et tombait en
mode jeton — mesure a l'epoque : 5 documents SAN visibles pour `tech-nrj`.

Le correctif est un choix de jeu de donnees, pas de code : le parapluie quitte
les listes d'acces du corpus, et chaque document n'est lisible que par sa
famille et par le responsable.
"""

from __future__ import annotations

from maintidoc.evaluation.scenarios import FAMILY_GROUPS, UMBRELLA_GROUP
from maintidoc.synth.catalog import ALL_MODELS


def test_no_model_grants_the_umbrella_group() -> None:
    coupables = [m.code for m in ALL_MODELS if UMBRELLA_GROUP in m.acl_groups]
    assert coupables == [], (
        f"ces modeles accordent encore « {UMBRELLA_GROUP} » : {coupables}"
    )


def test_every_model_is_readable_by_its_family_and_the_manager() -> None:
    """La politique voulue, enoncee une fois plutot que dix.

    Deux modeles la respectaient deja — `SAN-R240` et `UPS-R1500` — et ce sont
    precisement les seuls sur lesquels la demonstration du cloisonnement en
    mode jeton tenait. Les huit autres s'alignent.
    """
    attendu = {
        "san": {"maintenance_san", "responsable_maintenance"},
        "onduleur": {"maintenance_energie", "responsable_maintenance"},
    }
    for model in ALL_MODELS:
        assert set(model.acl_groups) == attendu[model.family], model.code


def test_a_technician_of_one_family_cannot_read_the_other() -> None:
    """Le fait qui manquait : l'isolation ne depend plus de l'identite choisie.

    Avant, cette assertion ne tenait que si l'appelant n'avait pas le
    parapluie. Comme l'annuaire le donne a tout le monde, elle ne tenait pas
    la ou cela comptait.
    """
    for model in ALL_MODELS:
        autre = "onduleur" if model.family == "san" else "san"
        groupes_etrangers = set(FAMILY_GROUPS[autre])
        assert not groupes_etrangers & set(model.acl_groups), model.code


def test_the_evaluation_groups_match_the_corpus() -> None:
    """Le piege que le commentaire de `scenarios.py` raconte deja.

    Une premiere version y ecrivait `maintenance_ups`, qui n'apparait sur
    aucun document : le scenario d'acces ne testait alors rien du tout. La
    garde compare les deux sources au lieu de les supposer d'accord.
    """
    porte_par_le_corpus = {g for m in ALL_MODELS for g in m.acl_groups}
    for family, groupes in FAMILY_GROUPS.items():
        assert groupes, family
        for groupe in groupes:
            assert groupe in porte_par_le_corpus, (
                f"« {groupe} » n'est accorde par aucun document du corpus"
            )
