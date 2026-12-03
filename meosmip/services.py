"""Services de configuration et de file d'attente MIP (sans HTTP)."""

import logging

from django.utils import timezone

from .models import MipRaceConfig, MipUpdate

logger = logging.getLogger(__name__)


def get_race_config(cid):
    """Configuration MIP d'une course (valeur par défaut si absente).

    Lecture seule : la ligne n'est créée qu'à la première modification
    (``set_relay_dns``) pour ne pas écrire en base depuis un simple GET.
    """
    config = MipRaceConfig.objects.filter(cid=cid).first()
    if config is None:
        config = MipRaceConfig(cid=cid)
    return config


def set_relay_dns(cid, enabled):
    """Active ou désactive le relais DNS d'une course."""
    config, _ = MipRaceConfig.objects.get_or_create(cid=cid)
    config.relay_dns = bool(enabled)
    config.save(update_fields=['relay_dns', 'updated_at'])
    logger.info(
        "set_relay_dns: cid=%s relay_dns=%s", cid, config.relay_dns
    )
    return config


def ensure_race_config(cid):
    """Crée la configuration MIP d'une course si elle n'existe pas.

    Appelé lorsqu'une course reçoit ses accès O'checklist : la fiche admin
    peut alors ouvrir directement la configuration MIP au lieu d'une liste
    vide. Le relais DNS reste désactivé par défaut.
    """
    config, created = MipRaceConfig.objects.get_or_create(cid=cid)
    if created:
        logger.info("ensure_race_config: configuration MIP créée pour cid=%s", cid)
    return config


def pending_updates(cid, lastid, limit=500):
    """Mises à jour postérieures au curseur ``lastid``.

    On ne filtre **pas** sur ``delivered_at`` : le curseur ``lastid`` du
    client MIP est la seule référence. Si une réponse se perd, le client
    redemande avec le même curseur et reçoit à nouveau les lignes ; la vue
    filtre ensuite les changements déjà appliqués dans MeOS, ce qui rend le
    rejeu inoffensif. ``delivered_at`` reste renseigné pour l'admin.
    """
    return list(
        MipUpdate.objects.filter(
            cid=cid,
            id__gt=lastid,
        ).order_by('id')[:limit]
    )


def mark_delivered(update_ids):
    """Marque les mises à jour comme livrées (idempotent)."""
    if not update_ids:
        return 0
    return MipUpdate.objects.filter(id__in=update_ids).update(
        delivered_at=timezone.now()
    )


def delete_race_data(cid):
    """Efface toute trace MIP d'une course supprimée."""
    MipUpdate.objects.filter(cid=cid).delete()
    MipRaceConfig.objects.filter(cid=cid).delete()
    logger.info("delete_race_data: données MIP effacées pour cid=%s", cid)


def delete_updates_for_reports(cid, report_ids):
    """Efface les mises à jour MIP issues de rapports supprimés.

    Les lignes déjà livrées sont supprimées aussi : si MeOS redemandait avec
    un ancien curseur ``lastid``, une modification annulée par la suppression
    du rapport ne doit pas être rejouée.
    """
    if not report_ids:
        return 0
    deleted, _ = MipUpdate.objects.filter(
        cid=cid,
        source_report_id__in=report_ids,
    ).delete()
    logger.info(
        "delete_updates_for_reports: cid=%s rapports=%s mises à jour=%s",
        cid, len(report_ids), deleted,
    )
    return deleted
