"""Petits utilitaires partagés par les applications du projet."""

import secrets

from django.conf import settings


def generate_race_secret():
    """Génère un secret aléatoire indevinable (clé API, jeton de gestion…)."""
    return secrets.token_urlsafe(32)


def absolute_url(request, path):
    """URL absolue à afficher à l'organisateur.

    Si ``PUBLIC_SITE_URL`` est défini (settings/env), on l'utilise toujours :
    l'organisateur voit alors l'URL de production canonique, même quand la
    page est ouverte en local ou derrière un proxy qui réécrit le Host.
    Sinon, on déduit l'URL de la requête courante.
    """
    base = (getattr(settings, 'PUBLIC_SITE_URL', '') or '').rstrip('/')
    if base:
        return f"{base}{path}"
    return request.build_absolute_uri(path)
