"""Assemblage de la chaine pour l'interface, separe de la vue.

Streamlit ne sait pas se tester sans navigateur. Tout ce qui decide quelque
chose vit donc ici, dans des fonctions ordinaires : quelles branches sont
disponibles, ce qui manque et pourquoi, comment degrader quand le materiel ne
suit pas. `app.py` ne fait qu'afficher.

La degradation n'est pas un detail d'implementation sur cette machine. Les
phases 3 et 6 ont etabli que sur 4 Go de VRAM le modele qui respecte le budget
du §9 ne certifie pas ses reponses et que celui qui les certifierait ne se
charge pas a cote de BGE-M3. Une interface qui se contenterait d'afficher une
erreur rendrait le projet indemontrable ; une interface qui masquerait le
probleme mentirait. Elle annonce donc ce qui fonctionne, et pourquoi le reste
ne fonctionne pas.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from maintidoc.contracts.principal import Principal
from maintidoc.ingestion.store import CorpusStore
from maintidoc.retrieval import (
    Bm25Index,
    NoReranker,
    Retriever,
    Space,
    VectorStore,
    build_reranker,
    build_text_embedder,
    build_visual_encoder,
)
from maintidoc.retrieval.coherence import Divergence, compare, signature
from maintidoc.retrieval.equipment import detect_model, document_codes

#: Ce que l'interface sait faire sans modele de generation.
MODE_RECHERCHE = "recherche"
#: La chaine complete, generation comprise.
MODE_COMPLET = "complet"


@dataclass
class Readiness:
    """Ce qui est disponible, et la raison de ce qui ne l'est pas.

    Chaque absence porte son motif : une interface de soutenance doit pouvoir
    repondre « pourquoi ? » sans qu'on aille lire les journaux.
    """

    dense: bool = False
    lexical: bool = False
    visual: bool = False
    reranker: bool = False
    generation: bool = False
    reasons: dict[str, str] = field(default_factory=dict)
    #: Defaut 7 : ce qui separe l'index du corpus derive, vide si tout concorde.
    divergence: Divergence = field(default_factory=Divergence)

    @property
    def mode(self) -> str:
        return MODE_COMPLET if self.generation else MODE_RECHERCHE

    @property
    def can_search(self) -> bool:
        return self.dense or self.lexical or self.visual

    def as_rows(self) -> list[tuple[str, bool, str]]:
        return [
            ("Recherche dense (BGE-M3)", self.dense, self.reasons.get("dense", "")),
            ("Recherche lexicale (BM25)", self.lexical, self.reasons.get("lexical", "")),
            ("Recherche visuelle (CLIP)", self.visual, self.reasons.get("visual", "")),
            ("Reordonnanceur", self.reranker, self.reasons.get("reranker", "")),
            ("Generation", self.generation, self.reasons.get("generation", "")),
            (
                "Index et corpus concordants",
                self.divergence.coherent,
                self.reasons.get("coherence", ""),
            ),
        ]


class StoreBusy(RuntimeError):
    """L'index local est deja ouvert par un autre processus.

    Qdrant en mode fichier pose un verrou exclusif : un seul processus a la
    fois. Deux onglets, ou une interface et une campagne d'evaluation en
    arriere-plan, et le second echoue. Ce n'est pas un defaut de l'interface
    mais une limite du mode de deploiement, et elle est dirimante pour une
    demonstration a plusieurs postes (§14). Le mode serveur de Qdrant la leve
    — il demande la virtualisation materielle, encore desactivee dans le BIOS.
    """


@dataclass
class Pipeline:
    retriever: Retriever
    corpus: CorpusStore
    store: VectorStore
    readiness: Readiness
    answerer: Any | None = None
    #: Les codes d'equipement du corpus indexe, pour reconnaitre le modele
    #: cite dans la question (defaut 17). Vides, aucune preference n'est
    #: appliquee et la recherche se comporte comme avant.
    equipment_codes: frozenset[str] = frozenset()

    def close(self) -> None:
        self.store.close()


def build_pipeline(
    settings,
    derived: Path,
    *,
    dense: bool = True,
    visual: bool = False,
    rerank: bool = False,
    generation: bool = True,
    store: VectorStore | None = None,
    model: str | None = None,
    llm_check: bool = False,
) -> Pipeline:
    """Assemble ce qui se charge, et note pourquoi le reste ne se charge pas.

    Aucun composant n'est obligatoire. Le defaut est volontairement maigre
    — dense + lexical, sans visuel ni reordonnanceur — parce que la phase 6 a
    mesure que c'est la configuration qui sert le mieux l'utilisateur sur
    cette machine : succes@10 de 1,000 pour 313 ms de p95, la ou le
    reordonnanceur coute 43,9 s par requete et evince la bonne reponse.
    """
    readiness = Readiness()
    corpus = CorpusStore(derived)
    elements = list(corpus.iter_all_elements())
    if not elements:
        raise FileNotFoundError(
            f"Corpus derive vide sous {derived} : lancer "
            "`python -m maintidoc.ingestion ingest`."
        )

    text_embedder = None
    if dense:
        try:
            text_embedder = build_text_embedder(settings)
            readiness.dense = True
        except (MemoryError, OSError) as exc:
            readiness.reasons["dense"] = f"{type(exc).__name__}: {exc}"

    visual_encoder = None
    if visual:
        try:
            visual_encoder = build_visual_encoder(settings)
            readiness.visual = True
            # Defaut 8. Le message citait la mesure de la phase 2 (17 vecteurs
            # distincts pour 46 figures), d'avant la regeneration du corpus et
            # la completion en carre : il affichait un etat qui n'existait plus.
            # Mesure actuelle : figure attendue dans les 5 premieres, 3,3 % ->
            # 16,7 %. La branche est active, pas fiable.
            readiness.reasons["visual"] = (
                "active, mais proche du hasard (defaut 8 : la figure attendue "
                "n'est dans les 5 premieres que dans 16,7 % des cas)"
            )
        except (MemoryError, OSError) as exc:
            readiness.reasons["visual"] = f"{type(exc).__name__}: {exc}"
    else:
        readiness.reasons["visual"] = "desactivee (defaut 8)"

    reranker = NoReranker()
    if rerank:
        try:
            reranker = build_reranker(settings)
            readiness.reranker = True
            readiness.reasons["reranker"] = (
                "actif, mais mesure nuisible : 43,9 s par requete et la bonne "
                "reponse evincee (defaut 9)"
            )
        except (MemoryError, OSError) as exc:
            readiness.reasons["reranker"] = f"{type(exc).__name__}: {exc}"
    else:
        readiness.reasons["reranker"] = "desactive (defaut 9)"

    lexical = Bm25Index.build(elements)
    readiness.lexical = True

    # `qdrant_local` existait depuis la phase 3 et n'etait lu nulle part : la
    # composition Docker posait bien `MAINTIDOC_QDRANT_URL`, mais l'interface
    # ouvrait quand meme le fichier local. Le serveur tournait donc a cote
    # sans servir a personne, et le defaut 15 — un seul processus a la fois —
    # restait entier dans le chemin applicatif.
    if store is None:
        store = open_store(settings, derived)
    readiness.reasons["qdrant"] = (
        "fichier local" if settings.qdrant_local else f"serveur {settings.qdrant_url}"
    )
    # Defaut 7 : la branche lexicale vient d'etre reconstruite depuis
    # `derived/`, la branche dense interroge un index ecrit ailleurs. Rien ne
    # garantissait qu'ils decrivent le meme corpus, et la fusion RRF melangeait
    # alors deux etats du monde en silence. On compare avant de servir.
    readiness.divergence = compare(
        {
            element.document_id: signature(
                element.document_version, element.acl_groups
            )
            for element in elements
        },
        store.indexed_documents(Space.TEXT),
    )
    if not readiness.divergence.coherent:
        readiness.reasons["coherence"] = readiness.divergence.motif()

    retriever = Retriever(
        store,
        text_embedder=text_embedder,
        visual_encoder=visual_encoder,
        lexical=lexical,
        reranker=reranker,
        max_evidence_chars=settings.max_evidence_chars,
        max_images=settings.max_images,
    )

    answerer = None
    if generation:
        answerer, reason = _try_generation(
            settings, corpus, model=model, llm_check=llm_check
        )
        readiness.generation = answerer is not None
        if reason:
            readiness.reasons["generation"] = reason
    else:
        readiness.reasons["generation"] = "desactivee par l'operateur"

    return Pipeline(
        retriever=retriever,
        corpus=corpus,
        store=store,
        readiness=readiness,
        answerer=answerer,
        equipment_codes=frozenset(
            document_codes(element.document_id for element in elements)
        ),
    )


def open_store(settings, derived: Path) -> VectorStore:
    """Ouvre le magasin de vecteurs, **une fois**.

    Qdrant en mode fichier refuse un second acces, y compris depuis le meme
    processus — verifie : la seconde ouverture leve « already accessed ».
    L'interface construisait une chaine par combinaison de cases cochees, et
    chacune rouvrait le magasin : cocher « Generation » apres le premier
    affichage butait donc sur le verrou. Le magasin est desormais ouvert ici et
    partage par l'appelant entre toutes les variantes (defaut 33).
    """
    if not settings.qdrant_local:
        return VectorStore.remote(settings.qdrant_url)
    try:
        return VectorStore.local(derived / "qdrant")
    except RuntimeError as exc:
        if "already accessed" in str(exc):
            raise StoreBusy(
                "L'index vectoriel est deja ouvert par un autre processus "
                "(Qdrant en mode fichier n'accepte qu'un seul acces). "
                "Fermer l'autre session, ou passer Qdrant en mode serveur "
                "avec MAINTIDOC_QDRANT_LOCAL=false."
            ) from exc
        raise


def _try_generation(
    settings, corpus: CorpusStore, *, model: str | None = None, llm_check: bool = False
) -> tuple[Any | None, str]:
    """Tente de monter la generation, et rend la raison de l'echec.

    Importe tard : `maintidoc.generation` tire Ollama, que l'extra `ui`
    n'installe pas. Une interface de recherche doit demarrer sur une machine
    qui n'a pas de modele.

    Defaut 32 : l'import visait `maintidoc.verification`, qui ne definit pas
    `LlmGroundingChecker` — la classe vit dans `maintidoc.generation.grounding`,
    la ou la ligne de commande l'importe. L'`ImportError` tombait dans la
    branche prevue pour un extra non installe, et l'interface annoncait
    « dependances absentes » sur un poste ou elles etaient toutes presentes.
    La generation n'a donc **jamais** pu demarrer depuis l'interface, ni depuis
    l'API qui monte sa chaine par cette fonction — et la raison affichee
    renvoyait vers un probleme d'installation qui n'existait pas.

    Le verificateur est lexical par defaut : c'est la configuration mesuree
    qui certifie en 39 s avec un seul appel au modele. Le verificateur par
    modele ajoute un appel, une vingtaine de secondes, et depasse le budget
    de 60 s en ligne de commande.
    """
    try:
        from maintidoc.generation.answering import Answerer
        from maintidoc.generation.client import OllamaVlmClient
        from maintidoc.generation.grounding import (
            LexicalGroundingChecker,
            LlmGroundingChecker,
        )
    except ImportError as exc:
        return None, f"dependances absentes ({exc.name}) : extra `agent` non installe"

    name = model or settings.vlm_model
    client = OllamaVlmClient(name, host=settings.ollama_host)
    try:
        if not client.available():
            return None, f"modele {name} indisponible via Ollama ({settings.ollama_host})"
    except Exception as exc:  # le serveur peut etre absent, pas seulement le modele
        return None, f"Ollama injoignable : {type(exc).__name__}: {exc}"

    checker = LlmGroundingChecker(client) if llm_check else LexicalGroundingChecker()
    answerer = Answerer(client, checker=checker, content=corpus.content)
    verification = "par le modele (+1 appel)" if llm_check else "lexicale"
    return answerer, f"{name}, verification {verification}"


def search(
    pipeline: Pipeline,
    question: str,
    principal: Principal,
    *,
    image: bytes | None = None,
    top_k: int = 8,
):
    """Une recherche, photo comprise (§14.1).

    La preference d'equipement est appliquee comme dans l'agent : sans elle,
    une question sur une baie precise rapportait les notes techniques de cinq
    machines voisines (defaut 17). `detect_model` ne rend un code que s'il est
    sans ambiguite, donc une question generale est traitee comme avant.
    """
    return pipeline.retriever.retrieve(
        question,
        principal,
        image=image,
        prefer_documents=detect_model(question, pipeline.equipment_codes),
        top_k=top_k,
    )


def build_service(settings, derived: Path):
    """Monte le service de maintenance (MCP) pour l'interface.

    Les points 3 et 4 du §14 — historique d'equipement, puis ticket prepare,
    approuve et cree — existaient en ligne de commande et dans l'API, mais pas
    dans l'interface. Le deroule de soutenance devait donc quitter l'ecran au
    milieu de la demonstration, et la conduite le signalait comme « a ne pas
    promettre ». Le service est le meme objet que celui de l'API : meme depot,
    meme signataire, donc meme politique d'acces et meme jeton a usage unique.

    Monte ici plutot que dans la vue pour la meme raison que le reste du
    module : une interface non testable est une interface dont les defauts se
    decouvrent en soutenance.
    """
    from maintidoc.mcp_server.approvals import ApprovalSigner
    from maintidoc.mcp_server.repository import MaintenanceRepository
    from maintidoc.mcp_server.service import MaintenanceService

    secret = settings.jwt_secret.get_secret_value() or "secret-de-developpement"
    return MaintenanceService(
        MaintenanceRepository(derived / "maintenance.sqlite3"),
        ApprovalSigner(secret, ttl_seconds=settings.approval_token_ttl_seconds),
    )
