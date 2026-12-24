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
    open_store,
    search,
)

DERIVED = CORPUS_DIR / "derived"

st.set_page_config(page_title="MaintiDoc", page_icon="🔧", layout="wide")


@st.cache_resource(show_spinner="Ouverture de l'index...")
def _store():
    """Un seul magasin par processus, partage par toutes les variantes.

    Qdrant en mode fichier refuse une seconde ouverture meme depuis le meme
    processus : chaque combinaison de cases rouvrait le magasin, et cocher
    « Generation » apres le premier affichage butait sur le verrou (defaut 33).
    """
    return open_store(get_settings(), DERIVED)


# `max_entries=1` : une seule chaine en memoire. Sans cela, passer de « dense »
# a « generation » gardait BGE-M3 charge dans la variante precedente, et le 7B
# ne trouvait plus la memoire qu'il lui faut.
@st.cache_resource(show_spinner="Chargement des modeles...", max_entries=1)
def _pipeline(
    dense: bool, visual: bool, rerank: bool, generation: bool,
    model: str, llm_check: bool,
):
    return build_pipeline(
        get_settings(),
        DERIVED,
        dense=dense,
        visual=visual,
        rerank=rerank,
        generation=generation,
        store=_store(),
        model=model,
        llm_check=llm_check,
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


def _maintenance_tab(principal: Principal, question: str) -> None:
    """Points 3 et 4 du §14 : historique MCP, puis ticket approuve puis cree.

    Les deux points existaient en ligne de commande et dans l'API, et nulle
    part dans l'interface : la conduite de soutenance demandait de quitter
    l'ecran au milieu de la demonstration. L'approbation reste en **deux
    temps** et en deux appels distincts, comme ailleurs — preparer le jeton,
    puis creer contre ce jeton — parce que c'est la garantie elle-meme : un
    seul bouton « creer » ne demontrerait aucune validation humaine.

    L'equipement est pre-rempli depuis la detection de la question, mais reste
    modifiable : la detection abregee (defaut 20) rend `SAN-R240`, qui est
    bien l'identifiant du depot, et le jury doit pouvoir en essayer un autre —
    y compris un interdit, qui doit etre refuse.
    """
    from maintidoc.contracts.tickets import TicketDraft
    from maintidoc.mcp_server.approvals import ApprovalError
    from maintidoc.mcp_server.service import AccessRefused, ToolError
    from maintidoc.retrieval.equipment import detect_model
    from maintidoc.ui.pipeline import build_service

    try:
        service = build_service(get_settings(), DERIVED)
    except (ValueError, OSError) as exc:
        st.error(f"Depot de maintenance indisponible : {exc}")
        return

    # Le parc visible, pas le parc entier : un technicien energie ne doit pas
    # lire dans un menu deroulant l'existence des baies SAN.
    parc = service.visible_equipment(user_id=principal.user_id)
    if not parc:
        st.info(
            "Aucun equipement accessible a cette identite dans le depot de "
            "maintenance. Le refus est le resultat attendu, pas une panne."
        )
        return

    # Les identifiants du depot ne sont pas les codes documentaires :
    # `SAN-RACK-240` cote maintenance, `SAN-R240` cote corpus. Les deriver
    # l'un de l'autre par decoupage s'est deja revele faux — `preferred_documents`
    # est une **chaine**, et `[0]` en prenait la premiere lettre, ce qui
    # pre-remplissait « S ». La detection est donc refaite sur les
    # identifiants eux-memes, avec la meme fonction qu'ailleurs : elle sait
    # rapprocher « SAN-RACK 240 » de `SAN-RACK-240` (defaut 20).
    identifiants = [fiche.equipment_id for fiche in parc]
    detecte = detect_model(question, identifiants)
    equipment = st.selectbox(
        "Equipement",
        identifiants,
        index=identifiants.index(detecte) if detecte in identifiants else 0,
        format_func=lambda ref: next(
            (f"{fiche.label} ({ref})" for fiche in parc if fiche.equipment_id == ref),
            ref,
        ),
        help="Parc visible a cette identite, pre-selectionne par la detection.",
    )

    st.subheader("Historique d'intervention")
    try:
        history = service.get_equipment_history(
            user_id=principal.user_id, equipment_id=equipment
        )
        tickets = service.get_open_tickets(
            user_id=principal.user_id, equipment_id=equipment
        )
    except AccessRefused as exc:
        # Le refus est le resultat, pas une panne : il demontre le point 6.
        st.error(f"Acces refuse : {exc}")
        st.caption(
            "Meme message que l'equipement soit inconnu ou interdit : "
            "un refus ne doit pas renseigner sur l'existence."
        )
        return
    except ToolError as exc:
        st.error(f"Outil en erreur : {exc}")
        return

    if history:
        st.dataframe(
            [
                {
                    "date": intervention.performed_at,
                    "nature": intervention.summary,
                    # `outcome`, pas `technician` : le contrat `Intervention`
                    # ne porte pas de technicien, et la garde de contrats l'a
                    # relevee avant qu'un clic ne le fasse. Quatrieme nom
                    # plausible jamais confronte au contrat.
                    "resultat": intervention.outcome,
                }
                for intervention in history
            ],
            width="stretch",
        )
    else:
        st.info("Aucune intervention enregistree.")

    st.subheader(f"Tickets ouverts ({len(tickets)})")
    for ticket in tickets:
        st.write(f"`{ticket.ticket_id}` — {ticket.title} ({ticket.status})")

    st.subheader("Preparer un ticket")
    st.caption(
        "Deux temps, deux appels : le jeton d'approbation est a usage unique "
        "et lie au contenu exact ci-dessous. Modifier le texte apres "
        "approbation invalide le jeton."
    )
    title = st.text_input("Intitule", value=f"Controle a programmer sur {equipment}")
    description = st.text_area(
        "Description",
        value="Constat issu de la consultation documentaire. "
        "Aucune manipulation effectuee.",
    )

    try:
        draft = TicketDraft(
            equipment_id=equipment, title=title, description=description
        )
    except Exception as exc:  # noqa: BLE001 - validation Pydantic, affichee telle quelle
        st.warning(f"Brouillon incomplet : {exc}")
        return

    cle = f"approbation::{draft.content_hash()}"
    gauche, droite = st.columns(2)

    with gauche:
        if st.button("1. Preparer l'approbation"):
            try:
                st.session_state[cle] = service.prepare_approval(
                    user_id=principal.user_id, draft=draft
                )
            except AccessRefused as exc:
                st.error(f"Acces refuse : {exc}")

    jeton = st.session_state.get(cle)
    if jeton is not None:
        st.success("Approbation en attente pour ce contenu exact.")

    with droite:
        if st.button("2. Approuver et creer", type="primary", disabled=jeton is None):
            try:
                created = service.create_ticket(
                    user_id=principal.user_id, draft=draft, approval=jeton
                )
            except AccessRefused as exc:
                st.error(f"Acces refuse : {exc}")
            except (ToolError, ApprovalError) as exc:
                # `ApprovalError` n'herite pas de `ToolError` : ce sont deux
                # familles soeurs, et `server.py` les attrape deja ensemble.
                # Ne retenir que `ToolError` ici aurait fait remonter une
                # trace brute sur le cas que la demonstration doit montrer —
                # un jeton rejoue ou expire. C'est l'ecart exact du defaut 24,
                # a un autre endroit.
                st.error(f"Creation refusee : {exc}")
            else:
                # Le jeton est a usage unique : le retirer de la session evite
                # qu'un second clic presente un rejeu comme un echec obscur.
                st.session_state.pop(cle, None)
                st.success(f"Ticket cree : `{created.ticket.ticket_id}`")
                st.caption(
                    "Un second clic sur le meme brouillon demanderait une "
                    "nouvelle approbation : le jeton ne se rejoue pas."
                )


def _effectuer_recherche(pipeline, question, principal, verified, photo, top_k, ready):
    """Fait la recherche une fois et rend de quoi la reafficher sans la refaire.

    Le dossier de preuves est conserve dans la session : un reexamen du script
    ne doit pas relancer une chaine qui coute entre 2 ms et 43 s, ni faire
    disparaitre ce qui est deja a l'ecran.
    """
    configure_audit()
    audit = AuditLog()
    audit.write(
        AuditEvent.IDENTITY_VERIFIED if verified else AuditEvent.IDENTITY_SELF_ASSERTED,
        user_id=principal.user_id,
        groups=sorted(principal.groups),
    )

    image_bytes = photo.getvalue() if photo is not None else None
    if image_bytes is not None and not ready.visual:
        st.warning(
            "Photo fournie, mais la branche visuelle est desactivee : "
            "l'image est ignoree. L'activer dans le panneau de gauche."
        )

    started = time.perf_counter()
    try:
        result = search(pipeline, question, principal, image=image_bytes, top_k=top_k)
    except AccessDenied as exc:
        audit.access_denied(user_id=principal.user_id, reason=str(exc))
        return {
            "user_id": principal.user_id, "result": None,
            "erreur": f"Acces refuse : {exc}", "elapsed": 0.0,
            "suspicion": inspect(question, channel=Channel.USER_QUESTION),
            "question": question,
        }
    return {
        "user_id": principal.user_id,
        "result": result,
        "erreur": "",
        "elapsed": (time.perf_counter() - started) * 1000,
        "suspicion": inspect(question, channel=Channel.USER_QUESTION),
        "question": question,
    }


def _reponse_tab(pipeline, result) -> None:
    """La reponse redigee — code qui n'avait jamais tourne.

    La generation ne demarrait pas (defaut 32), donc cet onglet n'a jamais
    execute sa branche « generation » avant le 23 decembre. Elle aurait leve
    AttributeError a sa premiere ligne : `answer()` rend un `AnsweringResult`,
    et l'onglet y lisait `.status`, `.citations`, `.uncertainties`, qui sont
    les champs de `AnswerV1`, porte par `.answer`. Un defaut masque par un
    autre ne se voit qu'une fois le premier corrige.

    Un second essai si la reponse est malformee, **sans l'image** : voir plus
    bas pourquoi un essai identique ne servirait a rien. Il est fait ici, dans
    l'interface, et non dans `Answerer` : la campagne doit continuer a mesurer
    le taux brut du modele, pas un taux lisse par une reprise.
    """
    from maintidoc.generation.answering import Answerer, MalformedAnswer
    from maintidoc.generation.client import GenerationError

    principal_answerer = pipeline.answerer
    # Second essai **sans image**, pas a l'identique. Mesure : avec une figure
    # dans le dossier, le prompt fait 3 960 jetons sur 4 096, la reponse est
    # coupee a 136 jetons (`done_reason=length`), deux fois sur deux. Refaire
    # le meme appel echoue donc de la meme facon ; retirer l'image libere
    # ~1 073 jetons et la legende de la figure reste dans le texte.
    # `content=None` est la voie deja prevue par `load_images`.
    sans_image = Answerer(
        principal_answerer.client,
        checker=principal_answerer.checker,
        content=None,
        num_ctx=principal_answerer.num_ctx,
        num_predict=principal_answerer.num_predict,
    )
    resultat = None
    for essai, answerer in ((1, principal_answerer), (2, sans_image)):
        try:
            libelle = (
                "Generation..." if essai == 1
                else "Reponse coupee : nouvel essai sans l'image (legende conservee)..."
            )
            with st.spinner(libelle):
                resultat = answerer.answer(result.bundle)
            if essai == 2:
                st.caption(
                    "Reponse obtenue au second essai, sans l'image de la "
                    "figure : avec elle, la fenetre de 4 096 jetons etait pleine."
                )
            break
        except MalformedAnswer:
            if essai == 2:
                st.error(
                    "Le modele a rendu deux reponses non conformes au contrat "
                    "(JSON interrompu), avec puis sans l'image. Les preuves "
                    "restent valables dans l'onglet Preuves ; reduire le nombre "
                    "d'elements de preuve et relancer."
                )
                return
        except GenerationError as exc:
            st.error(
                f"Le modele n'a pas repondu : {exc}. Le plus souvent, la "
                "memoire : Docker Desktop ou la branche dense occupent ce que "
                "le 7B demande."
            )
            return

    reponse = resultat.answer
    st.metric("Statut", reponse.status.value)
    if resultat.downgraded:
        st.warning(
            "Reponse retrogradee : une citation au moins n'a pas ete jugee "
            "soutenue par son passage."
        )
    st.write(reponse.answer)
    if reponse.clarification_question:
        st.info(f"Question de clarification : {reponse.clarification_question}")
    for citation in reponse.citations:
        st.caption(f"source : `{citation.ref}`")
    for note in reponse.uncertainties:
        st.warning(note)
    for note in resultat.warnings:
        st.caption(f"⚠ {note}")
    st.caption(f"{resultat.model} · {resultat.elapsed_ms / 1000:.1f} s")


def main() -> None:
    st.title("MaintiDoc — assistant documentaire de maintenance")

    st.sidebar.header("Configuration")
    generation = st.sidebar.checkbox(
        "Generation (Ollama)", value=True,
        help="Redige une reponse citee. Exige Docker quitte (defaut 21).",
    )
    modele = st.sidebar.selectbox(
        "Modele", ["qwen2.5vl:7b", "qwen2.5vl:3b"],
        disabled=not generation,
        help="7B : certifie ses citations, ~40 s. 3B : ~2x plus rapide, ne "
             "certifie pas toujours — la reponse peut etre retrogradee.",
    )
    llm_check = st.sidebar.checkbox(
        "Verifier les citations avec le modele", value=False,
        disabled=not generation,
        help="Un appel de plus, ~20 s. Decoche : verification lexicale, la "
             "configuration mesuree qui certifie en 39 s.",
    )
    dense = st.sidebar.checkbox(
        "Branche dense (BGE-M3)", value=not generation,
        help="Ne tient pas a cote du 7B sur cette machine : a laisser decoche "
             "avec la generation.",
    )
    visual = st.sidebar.checkbox(
        "Branche visuelle (CLIP)", value=False,
        help="Defaut 8 : CLIP confond les schemas. Ameliore le rappel, degrade "
             "le classement, et coute 87x en latence.",
    )
    rerank = st.sidebar.checkbox("Reordonnanceur", value=False,
                                 help="Defaut 9 : 43,9 s/requete, nuit a la precision.")

    principal, identity_msg, verified = _principal_from_sidebar()
    if verified:
        # Pas d'expression conditionnelle nue : Streamlit afficherait sa valeur.
        if principal:
            st.sidebar.success(identity_msg)
        else:
            st.sidebar.info(identity_msg)
    else:
        st.sidebar.warning(f"⚠ {identity_msg}")

    try:
        pipeline = _pipeline(dense, visual, rerank, generation, modele, llm_check)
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
                "Generation inactive : l'interface rend les preuves sourcees "
                "sans les resumer. Ce n'est plus une impossibilite materielle "
                "— l'enonce du defaut 11 s'est revele faux — mais une "
                "condition : le 7B certifie, Docker Desktop quitte "
                "(defaut 21), sans la branche dense."
            )

    # Une divergence n'est pas une degradation parmi d'autres : la fusion
    # melangerait deux etats du corpus et une citation pourrait renvoyer a une
    # page disparue. Elle sort donc du panneau replie (defaut 7).
    if not ready.divergence.coherent:
        st.warning(f"⚠ {ready.divergence.motif()}")
        st.caption(
            "Reindexer avant de demontrer : `uv run python -m maintidoc.retrieval index`. "
            "Les deux branches ne decrivent pas le meme corpus."
        )

    question = st.text_input(
        "Question", placeholder="Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?"
    )
    photo = st.file_uploader(
        "Photo prise sur site (facultatif)", type=["png", "jpg", "jpeg"],
        help="§14.1 : la photo interroge l'espace visuel par l'image elle-meme.",
    )
    # 6, comme l'agent : la configuration mesuree. A 8, une figure entre dans
    # le dossier, son image coute ~1 073 jetons, et il ne reste que 136 jetons
    # de reponse dans la fenetre de 4 096 — le JSON est coupe (defaut 34).
    top_k = st.slider("Elements de preuve", 3, 20, 6)

    # Streamlit rejoue le script entier a **chaque** interaction, et
    # `st.button` ne rend `True` que sur le passage qui suit le clic. Une
    # recherche non conservee disparaissait donc des qu'on touchait quoi que
    # ce soit d'autre : le premier bouton de l'onglet Maintenance effacait la
    # page qui le portait, et les points 3 et 4 du §14 etaient injouables en
    # pratique. Trouve par `AppTest`, pas par relecture — le second clic ne
    # trouvait plus aucun bouton a cliquer.
    CLE_RECHERCHE = "recherche"
    if st.button("Chercher", type="primary"):
        if not question.strip():
            st.warning("Poser une question.")
            return
        if principal is None:
            st.error("Aucune identite exploitable : voir le panneau de gauche.")
            return
        st.session_state[CLE_RECHERCHE] = _effectuer_recherche(
            pipeline, question, principal, verified, photo, top_k, ready
        )

    memoire = st.session_state.get(CLE_RECHERCHE)
    if memoire is None:
        return
    if principal is None or memoire["user_id"] != principal.user_id:
        # L'identite a change depuis la recherche : garder a l'ecran des
        # preuves obtenues sous une autre habilitation serait exactement le
        # genre de confusion que le cloisonnement doit empecher.
        st.session_state.pop(CLE_RECHERCHE, None)
        st.info("Identite modifiee : relancer la recherche.")
        return
    result = memoire["result"]
    elapsed = memoire["elapsed"]
    suspicion = memoire["suspicion"]
    if result is None:
        st.error(memoire["erreur"])
        return

    tabs = st.tabs(
        ["Preuves", "Reponse", "Maintenance (MCP)", "Securite", "Mesures"]
    )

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
            # La raison reelle, pas une phrase fixe : la phrase fixe disait
            # « Docker quitte, branche dense coupee » alors que la vraie cause
            # etait un import errone (defaut 32). Une consigne generique
            # renvoie l'utilisateur vers un probleme qu'il n'a pas.
            motif = ready.reasons.get("generation", "raison inconnue")
            st.info(
                f"Generation indisponible : {motif}. Les preuves ci-contre sont "
                "rendues telles quelles, avec leurs references — un resume non "
                "certifie serait pire qu'une absence de resume."
            )
        else:
            _reponse_tab(pipeline, result)

    with tabs[2]:
        _maintenance_tab(principal, question)

    with tabs[3]:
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

    with tabs[4]:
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
