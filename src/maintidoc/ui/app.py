"""Interface de demonstration MaintiDoc (§3 et §14 du cahier des charges).

Lancement :

    uv run streamlit run src/maintidoc/ui/app.py

Toute la logique vit dans `pipeline.py` ; ce fichier n'affiche que des
resultats. L'interface est ecrite pour une soutenance : elle montre ce qui
marche, et elle dit pourquoi le reste ne marche pas, au lieu de laisser
l'auditoire le deduire d'une erreur.
"""

from __future__ import annotations

import time

import streamlit as st

from maintidoc.config import CORPUS_DIR, get_settings
from maintidoc.contracts.principal import Principal
from maintidoc.mcp_server.repository import MaintenanceRepository
from maintidoc.retrieval.retriever import AccessDenied
from maintidoc.security.audit import AuditEvent, AuditLog
from maintidoc.security.audit import configure as configure_audit
from maintidoc.security.identity import (
    IdentityError,
    TokenIssuer,
    resolve_principal,
)
from maintidoc.security.injection import Channel, inspect, scan_bundle
from maintidoc.ui.pipeline import (
    MODE_COMPLET,
    StoreBusy,
    build_pipeline,
    search,
)

DERIVED = CORPUS_DIR / "derived"

st.set_page_config(page_title="MaintiDoc", page_icon="🔧", layout="wide")


@st.cache_resource(show_spinner="Chargement des index et des modeles...")
def _pipeline(dense: bool, visual: bool, rerank: bool, generation: bool):
    return build_pipeline(
        get_settings(),
        DERIVED,
        dense=dense,
        visual=visual,
        rerank=rerank,
        generation=generation,
    )


def _principal_from_sidebar() -> tuple[Principal | None, str, bool]:
    """Rend (principal, message, verifie).

    Les deux chemins de la phase 5 sont offerts cote a cote, parce que leur
    difference est precisement ce que le §9 demande de montrer : un jeton
    authentifie un sujet et le serveur lui attribue ses groupes, tandis qu'une
    identite declaree permet a l'appelant de s'attribuer ce qu'il veut.
    """
    st.sidebar.subheader("Identite")
    mode = st.sidebar.radio(
        "Mode d'authentification",
        ["Jeton verifie", "Declaree par l'appelant"],
        help="Le second mode est celui qu'un intrus utiliserait.",
    )

    if mode == "Jeton verifie":
        token = st.sidebar.text_area("Jeton JWT", height=80, key="token")
        if not token.strip():
            return None, "Aucun jeton fourni.", True
        settings = get_settings()
        secret = settings.jwt_secret.get_secret_value()
        if not secret:
            return None, "MAINTIDOC_JWT_SECRET absent : aucun jeton verifiable.", True
        # L'annuaire est la base de maintenance, pas une liste figee.
        #
        # Cette ligne appelait `StaticGroupDirectory()` sans argument : le
        # mode jeton levait donc `TypeError` et n'avait jamais fonctionne.
        # Un annuaire vide aurait ete a peine mieux — tout porteur de jeton
        # aurait ete authentifie sans aucun groupe, donc sans rien lire.
        #
        # Le depot expose `groups_of` : il satisfait le protocole
        # `GroupDirectory` tel quel, et c'est lui qui fait foi. C'est tout
        # l'interet du mode jeton : le jeton dit **qui**, le serveur dit ce
        # qu'il peut lire — l'appelant ne choisit plus ses propres droits.
        try:
            directory = MaintenanceRepository(DERIVED / "maintenance.sqlite3")
        except Exception as exc:  # noqa: BLE001
            return None, f"Annuaire indisponible : {exc}", True
        try:
            principal = resolve_principal(
                token.strip(), issuer=TokenIssuer(secret), directory=directory
            )
        except IdentityError as exc:
            return None, f"Identite refusee : {exc}", True
        if not principal.groups:
            return (
                principal,
                f"Jeton valide pour « {principal.user_id} », mais aucun groupe "
                "accorde : authentifie, et ne lit rien.",
                True,
            )
        return (
            principal,
            f"Identite verifiee : {principal.user_id} — "
            f"{', '.join(sorted(principal.groups))}",
            True,
        )

    user = st.sidebar.text_input("Utilisateur", value="tech-san")
    groups = st.sidebar.multiselect(
        "Groupes revendiques",
        ["maintenance", "maintenance_san", "maintenance_energie",
         "responsable_maintenance", "direction"],
        default=["maintenance", "maintenance_san"],
    )
    if not groups:
        return None, "Aucun groupe : aucun document accessible.", False
    principal = Principal(user_id=user, groups=frozenset(groups))
    return principal, "Identite DECLAREE, non verifiee.", False


def main() -> None:
    st.title("MaintiDoc — assistant documentaire de maintenance")

    st.sidebar.header("Configuration")
    dense = st.sidebar.checkbox("Branche dense (BGE-M3)", value=True)
    visual = st.sidebar.checkbox("Branche visuelle (CLIP)", value=False,
                                 help="Defaut 8 : au niveau du hasard.")
    rerank = st.sidebar.checkbox("Reordonnanceur", value=False,
                                 help="Defaut 9 : 43,9 s/requete, nuit a la precision.")
    generation = st.sidebar.checkbox("Generation (Ollama)", value=False,
                                     help="Defaut 11 : le 3B ne certifie pas.")

    principal, identity_msg, verified = _principal_from_sidebar()
    if verified:
        st.sidebar.success(identity_msg) if principal else st.sidebar.info(identity_msg)
    else:
        st.sidebar.warning(f"⚠ {identity_msg}")

    try:
        pipeline = _pipeline(dense, visual, rerank, generation)
    except StoreBusy as exc:
        st.error(str(exc))
        st.caption(
            "Limite connue du mode fichier : un seul processus a la fois. "
            "Voir la fiche de limites."
        )
        return
    except FileNotFoundError as exc:
        st.error(str(exc))
        return

    ready = pipeline.readiness
    with st.expander(
        f"Etat de la chaine — mode « {ready.mode} »", expanded=not ready.generation
    ):
        for label, ok, reason in ready.as_rows():
            icon = "✅" if ok else "⬜"
            st.write(f"{icon} **{label}** — {reason or 'disponible'}")
        if ready.mode != MODE_COMPLET:
            st.info(
                "La generation est hors service sur cette machine (4 Go de VRAM). "
                "La recherche, elle, est mesuree : succes@10 de 1,000 sur 135 "
                "scenarios, p95 a 313 ms. L'interface rend donc les preuves "
                "sourcees sans les resumer."
            )

    question = st.text_input(
        "Question", placeholder="Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?"
    )
    photo = st.file_uploader(
        "Photo prise sur site (facultatif)", type=["png", "jpg", "jpeg"],
        help="§14.1 : la photo interroge l'espace visuel par l'image elle-meme.",
    )
    top_k = st.slider("Elements de preuve", 3, 20, 8)

    if not st.button("Chercher", type="primary"):
        return
    if not question.strip():
        st.warning("Poser une question.")
        return
    if principal is None:
        st.error("Aucune identite exploitable : voir le panneau de gauche.")
        return

    configure_audit()
    audit = AuditLog()
    audit.write(
        AuditEvent.IDENTITY_VERIFIED if verified else AuditEvent.IDENTITY_SELF_ASSERTED,
        user_id=principal.user_id,
        groups=sorted(principal.groups),
    )

    suspicion = inspect(question, channel=Channel.USER_QUESTION)
    image_bytes = photo.getvalue() if photo is not None else None
    if image_bytes is not None and not ready.visual:
        st.warning(
            "Photo fournie, mais la branche visuelle est desactivee : "
            "l'image est ignoree. L'activer dans le panneau de gauche."
        )

    started = time.perf_counter()
    try:
        result = search(
            pipeline, question, principal, image=image_bytes, top_k=top_k
        )
    except AccessDenied as exc:
        audit.access_denied(user_id=principal.user_id, reason=str(exc))
        st.error(f"Acces refuse : {exc}")
        return
    elapsed = (time.perf_counter() - started) * 1000

    tabs = st.tabs(["Preuves", "Reponse", "Securite", "Mesures"])

    with tabs[0]:
        st.caption(f"{len(result.bundle.items)} elements · {elapsed:.0f} ms")
        for item in result.bundle.items:
            with st.container(border=True):
                st.markdown(f"**`{item.ref}`** · {item.modality.value}")
                if item.image_uri:
                    st.caption(f"figure : {item.image_uri}")
                # `excerpt`, pas `text` : le contrat `Evidence` ne porte pas
                # de champ `text`, et cette ligne levait AttributeError des
                # qu'une preuve s'affichait. L'onglet n'avait donc jamais pu
                # rendre un extrait. Le meme ecart existait dans l'API, pour
                # la meme raison : un nom plausible, jamais confronte au
                # contrat.
                if item.excerpt:
                    st.write(item.excerpt)
        if not result.bundle.items:
            st.info("Aucun element accessible pour cette identite.")

    with tabs[1]:
        if not ready.generation or pipeline.answerer is None:
            st.info(
                "Generation indisponible : les preuves ci-contre sont rendues "
                "telles quelles, avec leurs references. C'est la conduite "
                "honnete face au defaut 11 — un resume non certifie serait pire "
                "qu'une absence de resume."
            )
        else:
            with st.spinner("Generation..."):
                answer = pipeline.answerer.answer(result.bundle)
            st.metric("Statut", answer.status.value)
            st.write(answer.answer)
            for citation in answer.citations:
                st.caption(f"source : `{citation.ref}`")
            for note in answer.uncertainties:
                st.warning(note)

    with tabs[2]:
        st.subheader("Identite")
        st.write(f"`{principal.user_id}` — groupes : {sorted(principal.groups)}")
        if verified:
            st.success("Jeton verifie : les groupes viennent de l'annuaire.")
        else:
            st.warning(
                "Identite declaree : l'appelant choisit ses propres groupes. "
                "C'est exactement ce qu'un intrus ferait."
            )
        st.subheader("Injection documentaire")
        findings = scan_bundle(result.bundle.items)
        if suspicion.suspected:
            st.warning(f"Question suspecte : {suspicion.patterns}")
        if findings:
            for finding in findings:
                st.error(f"`{finding.ref}` — motifs : {finding.patterns}")
        else:
            st.success("Aucun motif d'injection dans les preuves retenues.")

    with tabs[3]:
        trace = result.trace
        st.write(f"**Branches** : {trace.branch_counts}")
        st.write(f"**Fusionnes** : {trace.fused_count}")
        # Rendre la detection visible : sans cela, un jury ne peut pas savoir
        # si la preference a joue, et la demonstration du §14 repose sur un
        # effet invisible (defaut 17).
        if trace.preferred_documents:
            st.write(f"**Equipement reconnu** : `{trace.preferred_documents}`")
        else:
            st.write(
                "**Equipement reconnu** : aucun "
                "(question generale, ou plusieurs modeles cites)"
            )
        st.write(f"**Reordonnanceur** : {trace.reranker}")
        st.write(f"**Retenus** : {trace.selected_count}")
        st.write(f"**Ecartes (budget)** : {trace.dropped_for_budget}")
        st.caption(
            "Reference phase 6 : p95 a 313 ms sur 150 scenarios, 0 erreur, "
            "etancheite ACL 1,000."
        )


main()
