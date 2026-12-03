"""Tests de l'admin MIP (enregistrement et configuration des vues)."""

from unittest.mock import MagicMock, patch

from django.contrib import admin

from meosmip.admin import MipRaceConfigAdmin, MipUpdateAdmin
from meosmip.models import MipRaceConfig, MipUpdate


class TestMipAdmin:

    def test_modeles_enregistres(self):
        assert MipRaceConfig in admin.site._registry
        assert MipUpdate in admin.site._registry

    def test_config_list_display(self):
        assert MipRaceConfigAdmin.list_display == (
            'cid', 'relay_dns', 'updated_at',
        )

    def test_mise_a_jour_list_display(self):
        assert 'delivered_at' in MipUpdateAdmin.list_display
        assert 'kind' in MipUpdateAdmin.list_filter

    def test_str_config(self):
        assert str(MipRaceConfig(cid=42)) == 'MIP 42'

    def test_str_mise_a_jour(self):
        update = MipUpdate(
            kind=MipUpdate.KIND_CARD, card='456', name='Alice',
        )
        assert str(update) == 'card 456 → Alice'


class TestMipRaceConfigAdminSaveModel:
    """Le changement de relais DNS depuis l'admin synchronise la file MIP."""

    def _admin(self):
        from meosmip.admin import MipRaceConfigAdmin
        from meosmip.models import MipRaceConfig
        return MipRaceConfigAdmin(MipRaceConfig, None)

    def _call(self, change, old_relay, new_relay):
        inst = self._admin()
        request = MagicMock()
        form = MagicMock()
        obj = MagicMock(pk=7, relay_dns=new_relay)
        with patch('meosmip.admin.MipRaceConfig') as MockConfig, \
             patch(
                 'django.contrib.admin.options.ModelAdmin.save_model'
             ) as mock_super, \
             patch('meosmip.relay.on_relay_dns_toggled') as mock_toggle:
            MockConfig.objects.filter.return_value.values_list.return_value \
                .first.return_value = old_relay
            inst.save_model(request, obj, form, change)
        self.mock_super = mock_super
        self.mock_toggle = mock_toggle
        return obj

    def test_activation_relaie_l_etat_du_dernier_rapport(self):
        self._call(change=True, old_relay=False, new_relay=True)
        self.mock_toggle.assert_called_once_with(7, True)

    def test_desactivation_annule_les_statuts_en_attente(self):
        self._call(change=True, old_relay=True, new_relay=False)
        self.mock_toggle.assert_called_once_with(7, False)

    def test_sans_changement_ne_touche_pas_a_la_file(self):
        self._call(change=True, old_relay=True, new_relay=True)
        self.mock_toggle.assert_not_called()

    def test_creation_avec_relais_active_la_file(self):
        self._call(change=False, old_relay=False, new_relay=True)
        self.mock_toggle.assert_called_once_with(7, True)

    def test_echec_du_relais_est_journalise(self):
        inst = self._admin()
        request = MagicMock()
        form = MagicMock()
        obj = MagicMock(pk=7, relay_dns=True)
        with patch('meosmip.admin.MipRaceConfig') as MockConfig, \
             patch('django.contrib.admin.options.ModelAdmin.save_model'), \
             patch(
                 'meosmip.relay.on_relay_dns_toggled',
                 side_effect=RuntimeError('boom'),
             ), patch('meosmip.admin.logger') as mock_logger:
            MockConfig.objects.filter.return_value.values_list.return_value \
                .first.return_value = False
            inst.save_model(request, obj, form, change=True)
        mock_logger.exception.assert_called_once()
