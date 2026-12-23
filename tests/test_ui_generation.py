"""La generation n'avait jamais pu demarrer depuis l'interface.

Deux defauts independants, dont chacun suffisait :

- **32** : `_try_generation` importait `LlmGroundingChecker` depuis
  `maintidoc.verification`, qui ne le definit pas. L'`ImportError` tombait
  dans la branche « extra non installe », et l'interface annoncait des
  dependances absentes sur un poste ou elles etaient toutes la. L'API montant
  sa chaine par la meme fonction, elle n'a jamais eu de generation non plus.
- **33** : en mode fichier, l'interface construisait une chaine par
  combinaison de cases, et chacune rouvrait le magasin de vecteurs — que Qdrant
  refuse de rouvrir, meme depuis le meme processus. Cocher « Generation » apres
  le premier affichage butait sur le verrou.
"""

from __future__ import annotations

from pathlib import Path

import pytest

DERIVED = Path(__file__).resolve().parents[1] / "corpus" / "derived"


def test_generation_is_built_when_the_model_answers(monkeypatch):
    """Le cas qui echouait toujours, sans Ollama : `available()` est simule.

    Ce test aurait echoue avant le correctif sur la ligne d'import, avant meme
    d'atteindre le client — c'est ce qui le rend utile.
    """
    from maintidoc.config import get_settings
    from maintidoc.generation.client import OllamaVlmClient
    from maintidoc.ingestion.store import CorpusStore
    from maintidoc.ui.pipeline import _try_generation

    monkeypatch.setattr(OllamaVlmClient, "available", lambda self: True)
    answerer, motif = _try_generation(get_settings(), CorpusStore(DERIVED))

    assert "dependances absentes" not in motif, motif
    assert answerer is not None, motif


def test_the_lexical_checker_is_the_default(monkeypatch):
    """La configuration mesuree qui certifie en 39 s avec un seul appel."""
    from maintidoc.config import get_settings
    from maintidoc.generation.client import OllamaVlmClient
    from maintidoc.generation.grounding import LexicalGroundingChecker
    from maintidoc.ingestion.store import CorpusStore
    from maintidoc.ui.pipeline import _try_generation

    monkeypatch.setattr(OllamaVlmClient, "available", lambda self: True)
    answerer, motif = _try_generation(get_settings(), CorpusStore(DERIVED))
    assert isinstance(answerer.checker, LexicalGroundingChecker), motif
    assert "lexicale" in motif


def test_the_model_can_be_chosen(monkeypatch):
    from maintidoc.config import get_settings
    from maintidoc.generation.client import OllamaVlmClient
    from maintidoc.ingestion.store import CorpusStore
    from maintidoc.ui.pipeline import _try_generation

    monkeypatch.setattr(OllamaVlmClient, "available", lambda self: True)
    _, motif = _try_generation(
        get_settings(), CorpusStore(DERIVED), model="qwen2.5vl:3b"
    )
    assert "qwen2.5vl:3b" in motif


def test_two_pipelines_can_share_one_store():
    """Defaut 33 : deux variantes, un seul magasin, aucun verrou heurte.

    La seconde construction rouvrait le magasin et levait `StoreBusy`.
    Un magasin en memoire suffit a le montrer : la propriete testee est que
    `build_pipeline` utilise celui qu'on lui donne au lieu d'en ouvrir un.
    """
    if not any(DERIVED.glob("elements/*.jsonl")):
        pytest.skip("corpus derive absent")
    from maintidoc.config import get_settings
    from maintidoc.retrieval import VectorStore
    from maintidoc.ui.pipeline import build_pipeline

    partage = VectorStore.memory()
    a = build_pipeline(get_settings(), DERIVED, dense=False, visual=False,
                       generation=False, store=partage)
    b = build_pipeline(get_settings(), DERIVED, dense=False, visual=False,
                       generation=False, store=partage)
    assert a.store is partage and b.store is partage
    partage.close()
