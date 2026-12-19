"""Tests du relais O'checklist → file MIP, sans base de données."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from meosmip import relay
from meosmip.models import MipUpdate
from results.models import STAT_DNS, STAT_OK


def _runner(**overrides):
    values = {
        'runner_id': '',
        'name': 'Alice',
        'bib': '',
        'card_number': '',
        'new_card': '',
        'start_status': 'Started OK',
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _competitor(**overrides):
    values = {
        'id': 1,
        'name': 'Alice',
        'bib': '',
        'card': '',
        'stat': STAT_OK,
        'cls': 10,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


# ─── _match_competitor ────────────────────────────────────────────────────────

class TestMatchCompetitor:

    def test_id_iof_numerique_avec_nom(self):
        competitor = _competitor(id=5, name='Alice')
        runner = _runner(runner_id='5', name='Alice')
        assert relay._match_competitor(runner, [competitor]) is competitor

    def test_id_iof_nom_different_continue(self):
        competitor = _competitor(id=5, name='Alice', bib='7')
        runner = _runner(runner_id='5', name='Bob', bib='7')
        assert relay._match_competitor(runner, [competitor]) is competitor

    def test_id_iof_non_numerique_ignore(self):
        competitor = _competitor(id=5, name='Alice', bib='7')
        runner = _runner(runner_id='SWE123', name='Bob', bib='7')
        assert relay._match_competitor(runner, [competitor]) is competitor

    def test_id_iof_ambigu_retourne_none(self):
        """Deux concurrents avec le même id dans la liste → ambiguïté → None."""
        competitors = [_competitor(id=5, name='Alice'),
                       _competitor(id=5, name='Alice')]
        runner = _runner(runner_id='5', name='Alice')
        assert relay._match_competitor(runner, competitors) is None

    def test_dossard_ambigu_retourne_none(self):
        competitors = [_competitor(id=1, bib='7'), _competitor(id=2, bib='007')]
        runner = _runner(bib='7')
        assert relay._match_competitor(runner, competitors) is None

    def test_ancienne_puce(self):
        competitor = _competitor(id=2, card='12345')
        runner = _runner(card_number='0012345')
        assert relay._match_competitor(runner, [competitor]) is competitor

    def test_puce_ambigu_retourne_none(self):
        competitors = [
            _competitor(id=1, card='123'),
            _competitor(id=2, card='123'),
        ]
        runner = _runner(card_number='123')
        assert relay._match_competitor(runner, competitors) is None

    def test_nom_exact(self):
        competitor = _competitor(id=3, name='Élodie Dupont')
        runner = _runner(name='elodie  dupont')
        assert relay._match_competitor(runner, [competitor]) is competitor

    def test_nom_ambigu_retourne_none(self):
        competitors = [
            _competitor(id=1, name='Alice'),
            _competitor(id=2, name='Alice'),
        ]
        assert relay._match_competitor(_runner(), competitors) is None

    def test_aucun_match(self):
        assert relay._match_competitor(_runner(name='Bob'), [
            _competitor(id=1, name='Alice'),
        ]) is None


# ─── _queue_card ──────────────────────────────────────────────────────────────

class TestQueueCard:

    def test_puce_absente_sans_attente(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = None
            assert relay._queue_card(42, _competitor(), _runner(), 7) == 0
        mock_filter.return_value.first.assert_called_once()

    def test_puce_absente_annule_attente(self):
        pending = MagicMock()
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_card(42, _competitor(), _runner(), 7) == 0
        pending.delete.assert_called_once()

    def test_puce_deja_appliquee_dans_meos(self):
        pending = MagicMock()
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            competitor = _competitor(card='123')
            assert relay._queue_card(
                42, competitor, _runner(new_card='00123'), 7,
            ) == 0
        pending.delete.assert_called_once()

    def test_attente_deja_au_bon_surplus(self):
        pending = MagicMock(card='456', name='Bob', source_report_id=1)
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_card(
                42, _competitor(card='123'), _runner(new_card='456'), 7,
            ) == 0
        pending.save.assert_called_once_with(
            update_fields=['name', 'source_report_id'],
        )
        assert pending.source_report_id == 7
        assert pending.name == 'Alice'

    def test_attente_mise_a_jour(self):
        pending = MagicMock(card='111', name='Alice', source_report_id=1)
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_card(
                42, _competitor(card='123'), _runner(new_card='456'), 7,
            ) == 1
        assert pending.card == '456'
        assert pending.source_report_id == 7
        pending.save.assert_called_once_with(
            update_fields=['card', 'name', 'source_report_id'],
        )

    def test_creation(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter, \
             patch.object(MipUpdate.objects, 'create') as mock_create:
            mock_filter.return_value.first.return_value = None
            assert relay._queue_card(
                42, _competitor(id=9, card='123', name='Alice'),
                _runner(new_card='456'), 7,
            ) == 1
        mock_create.assert_called_once_with(
            cid=42,
            competitor_id=9,
            kind=MipUpdate.KIND_CARD,
            card='456',
            name='Alice',
            source_report_id=7,
        )


# ─── _queue_status ────────────────────────────────────────────────────────────

class TestQueueStatus:

    def test_dns_deja_dans_meos(self):
        pending = MagicMock()
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_status(
                42, _competitor(stat=STAT_DNS),
                _runner(start_status='DNS'), 7,
            ) == 0
        pending.delete.assert_called_once()

    def test_dns_a_envoyer(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter, \
             patch.object(MipUpdate.objects, 'create') as mock_create:
            mock_filter.return_value.first.return_value = None
            assert relay._queue_status(
                42, _competitor(id=9), _runner(start_status='DNS'), 7,
            ) == 1
        mock_create.assert_called_once_with(
            cid=42,
            competitor_id=9,
            kind=MipUpdate.KIND_STATUS,
            status='NS',
            name='Alice',
            source_report_id=7,
        )

    def test_depart_ok_efface_dns(self):
        pending = MagicMock(status='NS')
        with patch.object(MipUpdate.objects, 'filter') as mock_filter, \
             patch.object(MipUpdate.objects, 'create') as mock_create:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_status(
                42, _competitor(id=9, stat=STAT_DNS),
                _runner(start_status='Started OK'), 7,
            ) == 1
        pending.delete.assert_called_once()
        assert mock_create.call_args.kwargs['status'] == 'OK'

    def test_depart_retarde_efface_dns(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter, \
             patch.object(MipUpdate.objects, 'create') as mock_create:
            mock_filter.return_value.first.return_value = None
            assert relay._queue_status(
                42, _competitor(id=9, stat=STAT_DNS),
                _runner(start_status='Late start'), 7,
            ) == 1
        assert mock_create.call_args.kwargs['status'] == 'OK'

    def test_pas_de_dns_sans_changement(self):
        pending = MagicMock()
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_status(
                42, _competitor(stat=STAT_OK),
                _runner(start_status='Started OK'), 7,
            ) == 0
        pending.delete.assert_called_once()

    def test_statut_non_observe_ignore(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            assert relay._queue_status(
                42, _competitor(), _runner(start_status='Other'), 7,
            ) == 0
        mock_filter.assert_not_called()

    def test_attente_meme_statut(self):
        pending = MagicMock(status='NS', name='Bob', source_report_id=1)
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = pending
            assert relay._queue_status(
                42, _competitor(stat=STAT_OK),
                _runner(start_status='DNS'), 7,
            ) == 0
        pending.save.assert_called_once_with(
            update_fields=['name', 'source_report_id'],
        )


# ─── relay_updates ────────────────────────────────────────────────────────────

class TestRelayUpdates:

    def test_rapport_introuvable(self):
        with patch('ochecklist.models.OchecklistReport') as MockReport:
            MockReport.objects.filter.return_value.first.return_value = None
            assert relay.relay_updates(7, 42) == 0

    def _setup(self, relay_dns=True, runners=None, competitors=None):
        report = MagicMock(id=7)
        report.runners.all.return_value = runners or []
        competitors = competitors if competitors is not None else [_competitor()]
        config = SimpleNamespace(relay_dns=relay_dns)
        return report, competitors, config

    def test_desactive_dns_supprime_les_attentes(self):
        report, competitors, config = self._setup(relay_dns=False)
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch('meosmip.relay.Mopcompetitor') as MockComp, \
             patch('meosmip.relay.get_race_config', return_value=config), \
             patch.object(MipUpdate.objects, 'filter') as mock_filter, \
             patch.object(relay, 'transaction') as mock_tx:
            MockReport.objects.filter.return_value.first.return_value = report
            MockComp.objects.filter.return_value = competitors
            mock_tx.atomic.return_value.__enter__ = lambda s: s
            mock_tx.atomic.return_value.__exit__ = MagicMock(return_value=False)
            assert relay.relay_updates(7, 42) == 0
        mock_filter.assert_called_once_with(
            cid=42,
            kind=MipUpdate.KIND_STATUS,
            delivered_at__isnull=True,
        )
        mock_filter.return_value.delete.assert_called_once()

    def test_relaye_puce_et_dns(self):
        runner = _runner(new_card='456', start_status='DNS')
        report, competitors, config = self._setup(runners=[runner])
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch('meosmip.relay.Mopcompetitor') as MockComp, \
             patch('meosmip.relay.get_race_config', return_value=config), \
             patch.object(MipUpdate.objects, 'filter'), \
             patch.object(relay, '_match_competitor',
                          return_value=competitors[0]) as mock_match, \
             patch.object(relay, '_queue_card', return_value=1) as mock_card, \
             patch.object(relay, '_queue_status', return_value=1) as mock_status, \
             patch.object(relay, 'transaction') as mock_tx:
            MockReport.objects.filter.return_value.first.return_value = report
            MockComp.objects.filter.return_value = competitors
            mock_tx.atomic.return_value.__enter__ = lambda s: s
            mock_tx.atomic.return_value.__exit__ = MagicMock(return_value=False)
            assert relay.relay_updates(7, 42) == 2
        mock_match.assert_called_once_with(runner, competitors)
        mock_card.assert_called_once_with(42, competitors[0], runner, 7)
        mock_status.assert_called_once_with(42, competitors[0], runner, 7)

    def test_coupe_dns_si_relais_inactif(self):
        runner = _runner(new_card='456', start_status='DNS')
        report, competitors, config = self._setup(
            relay_dns=False, runners=[runner],
        )
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch('meosmip.relay.Mopcompetitor') as MockComp, \
             patch('meosmip.relay.get_race_config', return_value=config), \
             patch.object(MipUpdate.objects, 'filter'), \
             patch.object(relay, '_match_competitor',
                          return_value=competitors[0]), \
             patch.object(relay, '_queue_card', return_value=1) as mock_card, \
             patch.object(relay, '_queue_status') as mock_status, \
             patch.object(relay, 'transaction') as mock_tx:
            MockReport.objects.filter.return_value.first.return_value = report
            MockComp.objects.filter.return_value = competitors
            mock_tx.atomic.return_value.__enter__ = lambda s: s
            mock_tx.atomic.return_value.__exit__ = MagicMock(return_value=False)
            assert relay.relay_updates(7, 42) == 1
        mock_card.assert_called_once()
        mock_status.assert_not_called()

    def test_doublon_meme_concurrent_ignore(self):
        runners = [_runner(name='Alice'), _runner(name='Alice')]
        report, competitors, config = self._setup(runners=runners)
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch('meosmip.relay.Mopcompetitor') as MockComp, \
             patch('meosmip.relay.get_race_config', return_value=config), \
             patch.object(MipUpdate.objects, 'filter'), \
             patch.object(relay, '_match_competitor',
                          return_value=competitors[0]), \
             patch.object(relay, '_queue_card', return_value=1) as mock_card, \
             patch.object(relay, '_queue_status', return_value=0), \
             patch.object(relay, 'transaction') as mock_tx:
            MockReport.objects.filter.return_value.first.return_value = report
            MockComp.objects.filter.return_value = competitors
            mock_tx.atomic.return_value.__enter__ = lambda s: s
            mock_tx.atomic.return_value.__exit__ = MagicMock(return_value=False)
            assert relay.relay_updates(7, 42) == 1
        assert mock_card.call_count == 1

    def test_aucun_concurrent_meos(self):
        runner = _runner(new_card='456')
        report, _, config = self._setup(runners=[runner], competitors=[])
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch('meosmip.relay.Mopcompetitor') as MockComp, \
             patch('meosmip.relay.get_race_config', return_value=config):
            MockReport.objects.filter.return_value.first.return_value = report
            MockComp.objects.filter.return_value = []
            assert relay.relay_updates(7, 42) == 0

    def test_coureur_sans_correspondant_meos_ignore(self):
        """Un coureur O'checklist sans concurrent MeOS est ignoré (continue)."""
        runner = _runner(name='Inconnu', new_card='456')
        report, competitors, config = self._setup(
            runners=[runner], competitors=[_competitor()],
        )
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch('meosmip.relay.Mopcompetitor') as MockComp, \
             patch('meosmip.relay.get_race_config', return_value=config), \
             patch.object(MipUpdate.objects, 'filter'), \
             patch.object(relay, '_match_competitor', return_value=None), \
             patch.object(relay, '_queue_card') as mock_card, \
             patch.object(relay, 'transaction') as mock_tx:
            MockReport.objects.filter.return_value.first.return_value = report
            MockComp.objects.filter.return_value = competitors
            mock_tx.atomic.return_value.__enter__ = lambda s: s
            mock_tx.atomic.return_value.__exit__ = MagicMock(return_value=False)
            assert relay.relay_updates(7, 42) == 0
        mock_card.assert_not_called()


# ─── on_relay_dns_toggled ─────────────────────────────────────────────────────

class TestOnRelayDnsToggled:

    def test_desactivation_efface_les_attentes(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            assert relay.on_relay_dns_toggled(42, False) == 0
        mock_filter.assert_called_once_with(
            cid=42,
            kind=MipUpdate.KIND_STATUS,
            delivered_at__isnull=True,
        )
        mock_filter.return_value.delete.assert_called_once()

    def test_activation_relaye_le_dernier_rapport(self):
        report = MagicMock(id=7)
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch.object(relay, 'relay_updates', return_value=3) as mock_relay:
            MockReport.objects.filter.return_value.order_by.return_value.first.return_value = report
            assert relay.on_relay_dns_toggled(42, True) == 3
        mock_relay.assert_called_once_with(7, 42)

    def test_activation_sans_rapport(self):
        with patch('ochecklist.models.OchecklistReport') as MockReport, \
             patch.object(relay, 'relay_updates') as mock_relay:
            MockReport.objects.filter.return_value.order_by.return_value.first.return_value = None
            assert relay.on_relay_dns_toggled(42, True) == 0
        mock_relay.assert_not_called()
