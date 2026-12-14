"""Endpoint MIP : MeOS interroge cette vue pour récupérer les mises à jour."""

import hmac
import logging

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from results.models import CompetitionConfig, Mopcompetitor, STAT_DNS

from .models import MipUpdate
from .services import mark_delivered, pending_updates
from .utils import build_mip_xml, normalize_card

logger = logging.getLogger(__name__)

MIP_BATCH_LIMIT = 500


def _mip_error(message, status):
    return HttpResponse(message, status=status, content_type='text/plain')


def _resolve_config(request, api_key):
    """Authentifie la requête et retourne ``(config, erreur)``."""
    if api_key:
        config = CompetitionConfig.objects.filter(api_key=api_key).first()
        if config is None:
            return None, _mip_error('Not found', 404)
        return config, None

    pwd = request.headers.get('Pwd', '')
    competition = request.headers.get('Competition', '').strip()

    if not pwd:
        return None, _mip_error('Unauthorized', 401)

    config = CompetitionConfig.objects.filter(api_key=pwd).first()
    if config is not None:
        if competition and competition != str(config.cid):
            return None, _mip_error('Competition mismatch', 403)
        return config, None

    global_password = getattr(settings, 'MOP_PASSWORD', '')
    if (
        global_password
        and hmac.compare_digest(
            pwd.encode('utf-8', 'replace'),
            global_password.encode('utf-8', 'replace'),
        )
    ):
        if not competition:
            return None, _mip_error('Missing Competition', 400)
        try:
            cid = int(competition)
        except (TypeError, ValueError):
            return None, _mip_error('Invalid Competition', 400)
        config = CompetitionConfig.objects.filter(cid=cid).first()
        if config is None:
            return None, _mip_error('Not found', 404)
        return config, None

    return None, _mip_error('Unauthorized', 401)


def _parse_lastid(request):
    raw = request.headers.get('lastid') or request.GET.get('lastid') or '0'
    try:
        lastid = int(raw)
    except (TypeError, ValueError):
        return None
    if lastid < 0:
        return None
    return lastid


def _group_rows(rows):
    """Regroupe les lignes par concurrent, en gardant la dernière valeur."""
    grouped = {}
    for row in rows:
        entry = grouped.setdefault(
            row.competitor_id,
            {'card': '', 'status': '', 'name': ''},
        )
        if row.kind == MipUpdate.KIND_CARD:
            entry['card'] = row.card
        elif row.kind == MipUpdate.KIND_STATUS:
            entry['status'] = row.status
        if row.name:
            entry['name'] = row.name
    return grouped


def _build_entries(config, grouped):
    competitors = {
        c.id: c
        for c in Mopcompetitor.objects.filter(
            cid=config.cid, id__in=list(grouped),
        )
    }
    entries = []
    for competitor_id, data in grouped.items():
        competitor = competitors.get(competitor_id)
        if competitor is None:
            continue

        card = data['card']
        if card and normalize_card(card) == normalize_card(competitor.card):
            card = ''

        status = data['status']
        if status == 'NS' and competitor.stat == STAT_DNS:
            status = ''
        elif status == 'OK' and competitor.stat != STAT_DNS:
            status = ''

        if not card and not status:
            continue

        entries.append({
            'local_id': competitor.id,
            'class_id': competitor.cls,
            'name': competitor.name,
            'card': card,
            'bib': competitor.bib,
            'status': status,
        })
    return entries


@csrf_exempt
@require_GET
@never_cache
def mip_updates(request, api_key=None):
    """Réponse ``MIPData`` contenant les mises à jour depuis ``lastid``."""
    config, error = _resolve_config(request, api_key)
    if error is not None:
        return error

    lastid = _parse_lastid(request)
    if lastid is None:
        return _mip_error('Invalid lastid', 400)

    rows = pending_updates(config.cid, lastid, limit=MIP_BATCH_LIMIT)
    if not rows:
        return HttpResponse(
            build_mip_xml([], lastid),
            content_type='text/xml; charset=utf-8',
        )

    grouped = _group_rows(rows)
    entries = _build_entries(config, grouped)

    new_lastid = rows[-1].id
    firstid = rows[0].id
    mark_delivered([row.id for row in rows])

    logger.info(
        "mip_updates: cid=%s lastid=%s → %s ligne(s), %s entrée(s)",
        config.cid, lastid, len(rows), len(entries),
    )
    return HttpResponse(
        build_mip_xml(entries, new_lastid, firstid=firstid),
        content_type='text/xml; charset=utf-8',
    )
