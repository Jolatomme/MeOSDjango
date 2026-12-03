"""Tests des services MIP (configuration et file d'attente), sans base."""

from unittest.mock import MagicMock, patch

import pytest

from meosmip import services
from meosmip.models import MipRaceConfig, MipUpdate


# ─── get_race_config ──────────────────────────────────────────────────────────

class TestGetRaceConfig:

    def test_ligne_existante(self):
        config = MagicMock(relay_dns=True)
        with patch.object(MipRaceConfig.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = config
            assert services.get_race_config(42) is config
        mock_filter.assert_called_once_with(cid=42)

    def test_ligne_absente_sans_ecriture(self):
        with patch.object(MipRaceConfig.objects, 'filter') as mock_filter:
            mock_filter.return_value.first.return_value = None
            config = services.get_race_config(42)
        assert isinstance(config, MipRaceConfig)
        assert config.cid == 42
        assert config.relay_dns is False
        assert config._state.adding is True


# ─── set_relay_dns ────────────────────────────────────────────────────────────

class TestEnsureRaceConfig:

    def test_cree_la_configuration_absente(self):
        config = MagicMock()
        with patch.object(MipRaceConfig.objects, 'get_or_create') as mock_get:
            mock_get.return_value = (config, True)
            result = services.ensure_race_config(42)
        assert result is config
        mock_get.assert_called_once_with(cid=42)

    def test_conserve_la_configuration_existante(self):
        config = MagicMock()
        with patch.object(MipRaceConfig.objects, 'get_or_create') as mock_get:
            mock_get.return_value = (config, False)
            assert services.ensure_race_config(42) is config


# ─── set_relay_dns ────────────────────────────────────────────────────────────

class TestSetRelayDns:

    def test_active_et_sauvegarde(self):
        config = MagicMock()
        with patch.object(MipRaceConfig.objects, 'get_or_create') as mock_get:
            mock_get.return_value = (config, True)
            result = services.set_relay_dns(42, True)
        assert result is config
        assert config.relay_dns is True
        config.save.assert_called_once_with(
            update_fields=['relay_dns', 'updated_at'],
        )

    def test_desactive(self):
        config = MagicMock()
        with patch.object(MipRaceConfig.objects, 'get_or_create') as mock_get:
            mock_get.return_value = (config, False)
            services.set_relay_dns(42, 0)
        assert config.relay_dns is False


# ─── pending_updates ──────────────────────────────────────────────────────────

class TestPendingUpdates:

    def test_filtre_par_curseur_sans_delivered(self):
        rows = [MagicMock(id=4), MagicMock(id=5)]
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.order_by.return_value.__getitem__.return_value = rows
            assert services.pending_updates(42, 3) == rows
        mock_filter.assert_called_once_with(cid=42, id__gt=3)
        kwargs = mock_filter.return_value.order_by.call_args.kwargs
        assert kwargs == {}  # order_by('id') positionnel

    def test_limite(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            chain = mock_filter.return_value.order_by.return_value
            chain.__getitem__.return_value = []
            services.pending_updates(42, 0, limit=50)
        chain.__getitem__.assert_called_once_with(slice(None, 50, None))


# ─── mark_delivered ───────────────────────────────────────────────────────────

class TestMarkDelivered:

    def test_liste_vide(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            assert services.mark_delivered([]) == 0
        mock_filter.assert_not_called()

    def test_marque_les_lignes(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter, \
             patch('meosmip.services.timezone.now',
                   return_value='maintenant'):
            mock_filter.return_value.update.return_value = 2
            assert services.mark_delivered([4, 5]) == 2
        mock_filter.assert_called_once_with(id__in=[4, 5])
        mock_filter.return_value.update.assert_called_once_with(
            delivered_at='maintenant',
        )


# ─── delete_race_data ─────────────────────────────────────────────────────────

class TestDeleteRaceData:

    def test_efface_config_et_file(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_updates, \
             patch.object(MipRaceConfig.objects, 'filter') as mock_config:
            services.delete_race_data(42)
        mock_updates.assert_called_once_with(cid=42)
        mock_updates.return_value.delete.assert_called_once()
        mock_config.assert_called_once_with(cid=42)
        mock_config.return_value.delete.assert_called_once()


# ─── delete_updates_for_reports ───────────────────────────────────────────────

class TestDeleteUpdatesForReports:

    def test_sans_rapport(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            assert services.delete_updates_for_reports(42, []) == 0
        mock_filter.assert_not_called()

    def test_supprime_toutes_les_lignes_des_rapports(self):
        with patch.object(MipUpdate.objects, 'filter') as mock_filter:
            mock_filter.return_value.delete.return_value = (3, {})
            assert services.delete_updates_for_reports(42, [1, 2]) == 3
        mock_filter.assert_called_once_with(
            cid=42, source_report_id__in=[1, 2],
        )
