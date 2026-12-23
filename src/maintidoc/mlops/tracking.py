"""Journalisation des campagnes vers MLflow.

Le §3 demande MLflow. Jusqu'ici le serveur tournait dans la composition mais
**rien n'ecrivait dedans** : la feuille de route cochait « suivi MLflow » alors
que le mot n'apparaissait dans aucun fichier Python. Ce module comble l'ecart.

Deux principes, tous deux appris dans ce projet :

1. **La degradation est explicite.** Si MLflow est injoignable, la campagne
   continue et le dit. Elle ne plante pas, et elle ne fait pas semblant
   d'avoir journalise. Un `TrackingResult` porte toujours la raison.
2. **Le rapport JSON reste la source.** MLflow ajoute la comparaison d'une
   execution a l'autre ; il ne remplace pas le fichier, qui est le livrable.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

#: Adresse par defaut : celle du service `mlflow` de la composition Docker.
DEFAULT_TRACKING_URI = "http://127.0.0.1:5000"

#: Nom de l'experience sous laquelle toutes les campagnes sont rangees.
DEFAULT_EXPERIMENT = "maintidoc-evaluation"

#: Stockage objet de la composition, vu depuis l'hote.
DEFAULT_S3_ENDPOINT = "http://127.0.0.1:8333"

#: Cles d'un rapport qui decrivent la configuration, pas un resultat. Elles
#: partent en parametres MLflow, les autres en metriques.
_PARAM_KEYS = frozenset(
    {
        "jeu",
        "modele",
        "verificateur",
        "echantillon",
        "preference_equipement",
        "configuration",
        "note",
    }
)


@dataclass(frozen=True)
class TrackingResult:
    """Ce que la journalisation a reellement fait.

    `logged` ment moins qu'un booleen seul : `reason` dit pourquoi quand c'est
    faux, et l'appelant peut l'afficher au lieu de laisser croire au succes.
    """

    logged: bool
    run_id: str = ""
    tracking_uri: str = ""
    reason: str = ""

    def describe(self) -> str:
        if self.logged:
            return f"MLflow : execution {self.run_id} sur {self.tracking_uri}"
        return f"MLflow : non journalise ({self.reason})"


#: MLflow n'accepte dans un nom de metrique que les alphanumeriques et
#: `_ - . espace : /`. Nos indicateurs s'appellent `succes@5`, `ndcg@5`,
#: `recall@20` : l'arobase est refusee par le serveur, qui rejette **tout le
#: lot** de metriques, pas seulement la fautive.
_ILLEGAL = re.compile(r"[^0-9A-Za-z_\-. :/]")


def _safe_name(name: str) -> str:
    """`recherche.succes@5` -> `recherche.succes_at_5`.

    L'arobase est remplacee par `_at_` plutot que supprimee, sinon `recall@5`
    et `recall@20` deviendraient `recall5` et `recall20` — lisibles, mais plus
    du tout alignes sur le vocabulaire des rapports JSON.
    """
    return _ILLEGAL.sub("_", name.replace("@", "_at_"))


def flatten_metrics(payload: Any, prefix: str = "") -> Iterator[tuple[str, float]]:
    """Aplatit un rapport imbrique en couples (nom, valeur numerique).

    Les rapports de campagne sont imbriques sur trois niveaux
    (`recherche.par_famille.visuel.ndcg@5`). MLflow ne prend que des scalaires :
    sans aplatissement, seule la poignee de cles de premier niveau serait
    comparable d'une execution a l'autre.

    Les booleens sont convertis — `seuil_90_atteint` vaut 0 ou 1, et c'est
    exactement la courbe qu'on veut voir.
    """
    if isinstance(payload, dict):
        for key, value in payload.items():
            if key in _PARAM_KEYS:
                continue
            yield from flatten_metrics(value, f"{prefix}{key}.")
    elif isinstance(payload, bool):
        yield _safe_name(prefix.rstrip(".")), float(payload)
    elif isinstance(payload, (int, float)):
        yield _safe_name(prefix.rstrip(".")), float(payload)


def _params(payload: dict) -> dict[str, str]:
    out: dict[str, str] = {}
    for key in _PARAM_KEYS:
        if key in payload:
            value = payload[key]
            out[key] = (
                json.dumps(value, ensure_ascii=False)
                if isinstance(value, (dict, list))
                else str(value)
            )
    return out


def _s3_environment() -> None:
    """Fait suivre au client les identifiants S3 que la composition Docker
    ne donne qu'au conteneur.

    MLflow televerse les pieces jointes **depuis le processus appelant**. Les
    variables `AWS_*` du `docker-compose.yml` ne concernent que le serveur :
    une campagne lancee sur l'hote n'en herite pas et echoue sur
    `NoCredentialsError`. On traduit donc les cles du projet
    (`S3_ACCESS_KEY` / `S3_SECRET_KEY`) vers les noms attendus par boto3,
    sans jamais ecraser une valeur deja posee par l'utilisateur.
    """
    pairs = (
        ("AWS_ACCESS_KEY_ID", "S3_ACCESS_KEY", "maintidoc"),
        ("AWS_SECRET_ACCESS_KEY", "S3_SECRET_KEY", ""),
    )
    for target, source, fallback in pairs:
        if not os.environ.get(target):
            value = os.environ.get(source) or _from_dotenv(source) or fallback
            if value:
                os.environ[target] = value
    os.environ.setdefault("MLFLOW_S3_ENDPOINT_URL", DEFAULT_S3_ENDPOINT)


def _from_dotenv(key: str) -> str:
    """Lit une cle dans le `.env` du projet, qui n'est pas charge ici.

    Le fichier est ignore par git : rien de ce qu'il contient ne quitte le
    poste, et la valeur n'est jamais journalisee.
    """
    path = Path.cwd() / ".env"
    if not path.is_file():
        return ""
    for line in path.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name.strip() == key:
            return value.strip()
    return ""


def log_campaign(
    payload: dict,
    *,
    run_name: str,
    tracking_uri: str | None = None,
    experiment: str = DEFAULT_EXPERIMENT,
) -> TrackingResult:
    """Journalise un rapport de campagne. N'echoue jamais bruyamment.

    `tracking_uri` prioritaire sur `MLFLOW_TRACKING_URI`, lui-meme prioritaire
    sur l'adresse de la composition Docker.
    """
    uri = tracking_uri or os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_TRACKING_URI

    try:
        import mlflow
    except ImportError:
        return TrackingResult(
            False, tracking_uri=uri, reason="paquet mlflow absent (extra `mlops`)"
        )

    # MLflow ecrit « 🏃 View run ... » sur la sortie standard a la fermeture de
    # chaque execution. Sur une console Windows en cp1252, cet emoji leve
    # UnicodeEncodeError **a l'interieur** de la bibliotheque : l'execution
    # restait creee mais vide, sans metrique et bloquee en RUNNING, et la
    # cause etait masquee par notre propre filet.
    #
    # Sa sortie est donc captee : nous affichons deja notre propre resume.
    _s3_environment()
    chatter = io.StringIO()
    try:
        with contextlib.redirect_stdout(chatter), contextlib.redirect_stderr(chatter):
            return _log(mlflow, payload, run_name, uri, experiment)
    except Exception as exc:  # noqa: BLE001
        # Un serveur eteint est le cas courant, pas une anomalie : la campagne
        # doit rendre son rapport quand meme.
        return TrackingResult(
            False, tracking_uri=uri, reason=f"{type(exc).__name__}: {exc}"
        )


def _log(mlflow, payload: dict, run_name: str, uri: str, experiment: str):
    """Le corps de la journalisation, sorties de MLflow deja captees."""
    mlflow.set_tracking_uri(uri)
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=run_name) as run:
        params = _params(payload)
        if params:
            mlflow.log_params(params)
        metrics = dict(flatten_metrics(payload))
        if metrics:
            mlflow.log_metrics(metrics)
        # Le rapport entier en piece jointe : les metriques aplaties perdent
        # les listes (fuites, erreurs_detail), qui sont justement ce qu'on
        # relit quand un chiffre surprend.
        #
        # Isole dans son propre filet : le televersement passe par S3 et
        # depend de `boto3` et du stockage objet. Laisser cet echec remonter
        # jetterait les metriques deja enregistrees, pour une piece jointe
        # qui existe de toute facon sur disque.
        attached = ""
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / f"{run_name}.json"
                path.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                mlflow.log_artifact(str(path))
        except Exception as exc:  # noqa: BLE001
            attached = f" (piece jointe non televersee : {type(exc).__name__})"
        return TrackingResult(
            True, run_id=run.info.run_id, tracking_uri=uri, reason=attached.strip()
        )
