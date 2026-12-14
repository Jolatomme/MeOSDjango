"""Relais des données O'checklist vers la file d'attente MIP.

Le relais est idempotent : il compare l'état courant de MeOS (``mopCompetitor``)
à l'état du rapport O'checklist et ne crée une mise à jour que si une
modification est réellement nécessaire. Il est appelé après chaque rapport
O'checklist (complet ou incrémental) et lors de l'activation du relais DNS.
"""

import logging

from django.db import transaction

from results.models import Mopcompetitor, STAT_DNS

from .models import MipUpdate
from .services import get_race_config
from .utils import normalize_bib, normalize_card, normalize_name

logger = logging.getLogger(__name__)


def _match_competitor(runner, competitors):
    """Retourne le concurrent MeOS correspondant, ou ``None`` si ambigu.

    Ordre : ID IOF numérique (garde-fou sur le nom), dossard, ancienne puce,
    puis nom exact normalisé. Un palier qui produit plusieurs candidats est
    considéré comme ambigu et interrompt la recherche.
    """
    # 1. ID IOF numérique, avec garde-fou sur le nom.
    runner_id = str(runner.runner_id or '').strip()
    if runner_id.isdigit():
        target_id = int(runner_id)
        target_name = normalize_name(runner.name)
        candidates = [
            c for c in competitors
            if c.id == target_id and normalize_name(c.name) == target_name
        ]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            return None

    # 2. Dossard.
    target_bib = normalize_bib(runner.bib)
    if target_bib:
        candidates = [
            c for c in competitors
            if normalize_bib(c.bib) == target_bib
        ]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            return None

    # 3. Ancienne puce.
    target_card = normalize_card(runner.card_number)
    if target_card:
        candidates = [
            c for c in competitors
            if normalize_card(c.card) == target_card
        ]
        if len(candidates) == 1:
            return candidates[0]
        if len(candidates) > 1:
            return None

    # 4. Nom exact normalisé.
    target_name = normalize_name(runner.name)
    if target_name:
        candidates = [
            c for c in competitors
            if normalize_name(c.name) == target_name
        ]
        if len(candidates) == 1:
            return candidates[0]

    return None


def _queue_card(cid, competitor, runner, report_id):
    """Crée/met à jour une mise à jour de puce si nécessaire."""
    target = normalize_card(runner.new_card)
    pending = MipUpdate.objects.filter(
        cid=cid,
        competitor_id=competitor.id,
        kind=MipUpdate.KIND_CARD,
        delivered_at__isnull=True,
    ).first()

    if not target or normalize_card(competitor.card) == target:
        if pending is not None:
            pending.delete()
        return 0

    if pending is not None:
        if pending.card == target:
            if pending.name != competitor.name or pending.source_report_id != report_id:
                pending.name = competitor.name
                pending.source_report_id = report_id
                pending.save(update_fields=['name', 'source_report_id'])
            return 0
        pending.card = target
        pending.name = competitor.name
        pending.source_report_id = report_id
        pending.save(update_fields=['card', 'name', 'source_report_id'])
        return 1

    MipUpdate.objects.create(
        cid=cid,
        competitor_id=competitor.id,
        kind=MipUpdate.KIND_CARD,
        card=target,
        name=competitor.name,
        source_report_id=report_id,
    )
    return 1


def _queue_status(cid, competitor, runner, report_id):
    """Crée/met à jour une mise à jour DNS/OK si nécessaire."""
    if runner.start_status not in ('DNS', 'Started OK', 'Late start'):
        return 0

    pending = MipUpdate.objects.filter(
        cid=cid,
        competitor_id=competitor.id,
        kind=MipUpdate.KIND_STATUS,
        delivered_at__isnull=True,
    ).first()

    if runner.start_status == 'DNS':
        if competitor.stat == STAT_DNS:
            # Déjà DNS dans MeOS : toute mise à jour en attente est obsolète.
            if pending is not None:
                pending.delete()
            return 0
        target = 'NS'
    elif runner.start_status in ('Started OK', 'Late start'):
        if competitor.stat != STAT_DNS:
            # Rien à effacer : un éventuel NS en attente est obsolète.
            if pending is not None:
                pending.delete()
            return 0
        target = 'OK'

    if pending is not None:
        if pending.status == target:
            pending.name = competitor.name
            pending.source_report_id = report_id
            pending.save(update_fields=['name', 'source_report_id'])
            return 0
        # Statut opposé en attente : on l'annule avant de créer le bon.
        pending.delete()

    MipUpdate.objects.create(
        cid=cid,
        competitor_id=competitor.id,
        kind=MipUpdate.KIND_STATUS,
        status=target,
        name=competitor.name,
        source_report_id=report_id,
    )
    return 1


def relay_updates(report_id, cid):
    """Traite tous les coureurs d'un rapport et alimente la file MIP.

    Retourne le nombre de lignes créées ou mises à jour. Les erreurs de
    rapprochement (concurrent absent, homonymes) sont silencieuses : le
    rapport O'checklist reste valable même si MeOS ne connaît pas encore le
    coureur.
    """
    from ochecklist.models import OchecklistReport

    report = OchecklistReport.objects.filter(id=report_id, cid=cid).first()
    if report is None:
        return 0

    config = get_race_config(cid)
    competitors = list(Mopcompetitor.objects.filter(cid=cid))

    if not config.relay_dns:
        MipUpdate.objects.filter(
            cid=cid,
            kind=MipUpdate.KIND_STATUS,
            delivered_at__isnull=True,
        ).delete()

    if not competitors:
        return 0

    changed = 0
    matched_ids = set()
    with transaction.atomic():
        for runner in report.runners.all():
            competitor = _match_competitor(runner, competitors)
            if competitor is None:
                continue
            if competitor.id in matched_ids:
                logger.warning(
                    "relay_updates: plusieurs coureurs O'checklist pour le "
                    "concurrent MeOS %s (cid=%s) — doublon ignoré",
                    competitor.id, cid,
                )
                continue
            matched_ids.add(competitor.id)

            changed += _queue_card(cid, competitor, runner, report.id)
            if config.relay_dns:
                changed += _queue_status(cid, competitor, runner, report.id)

    if changed:
        logger.info(
            "relay_updates: cid=%s rapport=%s → %s mise(s) à jour MIP",
            cid, report.id, changed,
        )
    return changed


def on_relay_dns_toggled(cid, enabled):
    """Réagit à l'activation/désactivation du relais DNS d'une course."""
    if not enabled:
        MipUpdate.objects.filter(
            cid=cid,
            kind=MipUpdate.KIND_STATUS,
            delivered_at__isnull=True,
        ).delete()
        return 0

    from ochecklist.models import OchecklistReport

    report = (
        OchecklistReport.objects.filter(cid=cid)
        .order_by('-created')
        .first()
    )
    if report is None:
        return 0
    return relay_updates(report.id, cid)
