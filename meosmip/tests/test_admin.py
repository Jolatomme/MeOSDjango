"""Tests de l'admin MIP (enregistrement et configuration des vues)."""

from unittest.mock import MagicMock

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
