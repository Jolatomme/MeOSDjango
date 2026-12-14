"""Petits utilitaires partagés par les applications du projet."""

import secrets

from django.conf import settings


def generate_race_secret():
    """Génère un secret aléatoire indevinable (clé API, jeton de gestion…)."""
    return secrets.token_urlsafe(32)


# Alphabet sans caractères ambigus (0/o, 1/l/i) : le code est saisi à la
# main dans l'application Android.
OCHECKLIST_CODE_ALPHABET = 'abcdefghijkmnpqrstuvwxyz23456789'
OCHECKLIST_CODE_LENGTH = 8


def generate_ochecklist_code():
    """Code court et lisible de l'URL d'envoi O'checklist (40 bits).

    Le code est indépendant du jeton de la page de suivi : il ne sert qu'à
    l'URL ``/o/<code>`` saisie manuellement dans l'application.
    """
    return ''.join(
        secrets.choice(OCHECKLIST_CODE_ALPHABET)
        for _ in range(OCHECKLIST_CODE_LENGTH)
    )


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
