"""LangChain dans MaintiDoc : prompting, validation des sorties, recuperation (§6).

Le §6 du cahier des charges : « LangChain fournit les composants de
recuperation, de prompting et de validation des sorties ». Les trois sont ici,
sous leur interface LangChain, et chacun garde la propriete que le projet
avait mesuree avant lui.

* `ChatPromptTemplate` porte les prompts versionnes de `prompts/` ; le rendu
  est identique a l'octet et l'empreinte SHA-256 inchangee.
* `BaseOutputParser` porte la validation contre `AnswerV1`, **stricte** : une
  reponse coupee est refusee.
* `BaseRetriever` porte la recherche hybride ; le filtre d'acces reste lie a
  l'identite, avant tout score.

**Pourquoi un analyseur strict, et pas `PydanticOutputParser`.** Mesure du
23 decembre : l'analyseur fourni par LangChain **repare** un JSON tronque — il
referme les accolades manquantes — et valide alors une reponse coupee au
milieu d'une phrase. Le defaut 34 montre que ces coupures arrivent ici
(`done_reason=length`, deux fois sur deux avec une figure). Accepter une
reponse amputee et la presenter comme sourcee serait pire que la refuser :
l'analyseur de MaintiDoc est donc un `BaseOutputParser` LangChain, mais sa
regle reste celle de Pydantic. `tests/test_langchain_bridge.py` fixe les deux
comportements.

**Pourquoi le modele n'est pas un `ChatModel` LangChain.** Le client Ollama
du projet impose le schema `AnswerV1` au decodage (`format=`) et passe par le
compteur de budget (`metering.py`). Un adaptateur LangChain de plus ne lui
ajouterait rien et ferait passer un appel hors du compteur — exactement le
trou que `metering.py` a ferme.
"""

from __future__ import annotations

from string import Template
from typing import Any

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.output_parsers import BaseOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict

from maintidoc.contracts import AnswerV1, Principal
from maintidoc.prompts import PromptTemplate


def _escape(literal: str) -> str:
    return literal.replace("{", "{{").replace("}", "}}")


def _to_fstring(text: str) -> str:
    """`$nom` et `${nom}` deviennent `{nom}` ; tout le reste est echappe.

    Les prompts du depot sont ecrits pour `string.Template` parce que les
    preuves contiennent des accolades (tableaux, JSON). La conversion lit le
    gabarit avec **le motif meme** de `string.Template`, si bien que les deux
    rendus ne peuvent pas diverger sur ce qui est un emplacement.
    """
    parts: list[str] = []
    position = 0
    for match in Template.pattern.finditer(text):
        parts.append(_escape(text[position:match.start()]))
        if match.group("escaped") is not None:
            parts.append("$")
        elif match.group("named") or match.group("braced"):
            parts.append("{" + (match.group("named") or match.group("braced")) + "}")
        else:
            raise ValueError(f"Emplacement invalide dans le gabarit : {match.group(0)!r}")
        position = match.end()
    parts.append(_escape(text[position:]))
    return "".join(parts)


def to_chat_prompt(template: PromptTemplate) -> ChatPromptTemplate:
    """Le prompt versionne, sous forme de `ChatPromptTemplate` LangChain.

    Le message systeme est pris **tel quel** (il n'a jamais ete un gabarit) ;
    seul le message utilisateur porte des emplacements.
    """
    return ChatPromptTemplate.from_messages(
        [("system", _escape(template.system)), ("human", _to_fstring(template.user))]
    )


def render_messages(template: PromptTemplate, **values: Any) -> tuple[str, str]:
    """(systeme, utilisateur) rendus par LangChain.

    Strict comme `PromptTemplate.render_user` : un emplacement sans valeur leve
    au lieu de laisser partir un prompt a moitie rempli.
    """
    prompt = to_chat_prompt(template)
    missing = set(prompt.input_variables) - values.keys()
    if missing:
        raise KeyError(f"Valeurs manquantes pour {template.name} : {sorted(missing)}")
    system, user = prompt.format_messages(**values)
    return str(system.content), str(user.content)


class AnswerV1Parser(BaseOutputParser[AnswerV1]):
    """Validation des sorties : composant LangChain, regle stricte de `AnswerV1`.

    Leve `MalformedAnswer` — la meme exception qu'avant — pour qu'aucun
    appelant n'ait a changer ce qu'il attrape (voir `test_surface_des_refus`).
    """

    def parse(self, text: str) -> AnswerV1:
        from maintidoc.generation.answering import parse_answer

        return parse_answer(text)

    def get_format_instructions(self) -> str:
        return (
            "Reponds par un unique objet JSON conforme au schema AnswerV1 ; "
            "le decodage est contraint par ce schema."
        )

    @property
    def _type(self) -> str:
        return "maintidoc_answer_v1_strict"


class EvidenceRetriever(BaseRetriever):
    """La recherche hybride de MaintiDoc, sous l'interface `BaseRetriever`.

    L'identite est **liee a la construction**, pas passee a chaque requete : un
    composant LangChain en aval ne peut donc pas elargir les droits en
    changeant un argument. Chaque `Document` porte sa reference
    `document:page:element`, celle que la verification des citations attend.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    retriever: Any
    principal: Principal
    top_k: int = 6
    prefer_documents: Any = None

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        result = self.retriever.retrieve(
            query,
            self.principal,
            prefer_documents=self.prefer_documents,
            top_k=self.top_k,
        )
        return [
            Document(
                page_content=item.excerpt or "",
                metadata={
                    "ref": item.ref,
                    "document_id": item.document_id,
                    "page": item.page,
                    "element_id": item.element_id,
                    "modality": item.modality.value,
                    "branch": item.branch.value,
                    "rank": item.rank,
                    "image_uri": item.image_uri,
                },
            )
            for item in result.bundle.items
        ]
