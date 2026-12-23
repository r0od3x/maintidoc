"""API HTTP — le composant du §3 qui manquait au projet.

La feuille de route cochait « le scenario complet passe par l'API, le tout en
HTTP » alors qu'aucune ligne n'existait. Ce paquet comble l'ecart.
"""

from maintidoc.api.app import create_app

__all__ = ["create_app"]
