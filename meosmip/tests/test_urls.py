"""Tests de routage de l'application meosmip."""

import pytest
from django.urls import resolve, reverse

from meosmip import views


class TestMipUrls:

    def test_url_generique_resout(self):
        match = resolve('/mip/')
        assert match.func is views.mip_updates
        assert match.kwargs == {}

    def test_url_secrete_resout(self):
        match = resolve('/mip/cle-secrete/')
        assert match.func is views.mip_updates
        assert match.kwargs == {'api_key': 'cle-secrete'}

    def test_reverse_generique(self):
        assert reverse('meosmip:updates') == '/mip/'

    def test_reverse_secrete(self):
        assert reverse(
            'meosmip:updates_key', kwargs={'api_key': 'cle-secrete'},
        ) == '/mip/cle-secrete/'
