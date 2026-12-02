"""
Tests pour le routage de ochecklist/urls.py.

Couvre :
  - Résolution de chaque URL nommée vers la bonne vue
  - Présence de toutes les routes dans urlpatterns
"""

import pytest
from django.urls import resolve, reverse, NoReverseMatch, Resolver404

from ochecklist import views as ochecklist_views
from ochecklist.views import (
    ochecklist_update,
    race_home,
    report_version,
    clear_reports,
    report_detail,
    runner_detail,
)

TOKEN = 'jeton-de-test'
CODE = 'k7m2p9xd'


# ─── Tests résolution d'URL ───────────────────────────────────────────────────

class TestURLResolution:
    """Vérifie que chaque URL résout vers la bonne fonction de vue."""

    def test_update_url_resout(self):
        match = resolve(f'/o/{CODE}/')
        assert match.func is ochecklist_update
        assert match.kwargs == {'code': CODE}

    def test_update_url_sans_slash_resout(self):
        """L'app Android peut être configurée sans slash final."""
        match = resolve(f'/o/{CODE}')
        assert match.func is ochecklist_update
        assert match.kwargs == {'code': CODE}

    def test_update_url_nom(self):
        assert reverse(
            'ochecklist_update', kwargs={'code': CODE},
        ) == f'/o/{CODE}'

    def test_race_home_url_resout(self):
        match = resolve(f'/ochecklist/{TOKEN}/')
        assert match.func is race_home
        assert match.kwargs == {'token': TOKEN}

    def test_race_home_url_nom(self):
        assert reverse(
            'ochecklist_race_home', kwargs={'token': TOKEN},
        ) == f'/ochecklist/{TOKEN}/'

    def test_clear_url_resout(self):
        match = resolve(f'/ochecklist/{TOKEN}/clear/')
        assert match.func is clear_reports
        assert match.kwargs == {'token': TOKEN}

    def test_clear_url_nom(self):
        assert reverse(
            'ochecklist_clear_reports', kwargs={'token': TOKEN},
        ) == f'/ochecklist/{TOKEN}/clear/'

    def test_version_url_resout(self):
        match = resolve(f'/ochecklist/{TOKEN}/version/')
        assert match.func is report_version
        assert match.kwargs == {'token': TOKEN}

    def test_version_url_nom(self):
        assert reverse(
            'ochecklist_version', kwargs={'token': TOKEN},
        ) == f'/ochecklist/{TOKEN}/version/'

    def test_report_detail_url_resout(self):
        match = resolve(f'/ochecklist/{TOKEN}/42/')
        assert match.func is report_detail
        assert match.kwargs == {'token': TOKEN, 'report_id': 42}

    def test_report_detail_url_nom(self):
        assert reverse(
            'ochecklist_report_detail',
            kwargs={'token': TOKEN, 'report_id': 99},
        ) == f'/ochecklist/{TOKEN}/99/'

    def test_runner_detail_url_resout(self):
        match = resolve(f'/ochecklist/{TOKEN}/runner/7/')
        assert match.func is runner_detail
        assert match.kwargs == {'token': TOKEN, 'runner_id': 7}

    def test_runner_detail_url_nom(self):
        assert reverse(
            'ochecklist_runner_detail',
            kwargs={'token': TOKEN, 'runner_id': 3},
        ) == f'/ochecklist/{TOKEN}/runner/3/'

    def test_anciennes_urls_supprimees(self):
        """La page générique et l'ancienne URL d'envoi n'existent plus."""
        with pytest.raises(Resolver404):
            resolve('/ochecklist/')
        with pytest.raises(Resolver404):
            resolve(f'/ochecklist/update/{TOKEN}/')


# ─── Tests reverse avec kwargs ────────────────────────────────────────────────

class TestURLReverse:

    def test_report_detail_kwargs(self):
        url = reverse(
            'ochecklist_report_detail',
            kwargs={'token': TOKEN, 'report_id': 123},
        )
        assert url == f'/ochecklist/{TOKEN}/123/'

    def test_runner_detail_kwargs(self):
        url = reverse(
            'ochecklist_runner_detail',
            kwargs={'token': TOKEN, 'runner_id': 456},
        )
        assert url == f'/ochecklist/{TOKEN}/runner/456/'

    def test_update_kwargs_vides(self):
        """L'URL update exige le code d'envoi de la course."""
        with pytest.raises(NoReverseMatch):
            reverse('ochecklist_update', kwargs={})


# ─── Tests urlpatterns ────────────────────────────────────────────────────────

class TestURLPatterns:
    """Vérifie l'intégrité de la liste urlpatterns."""

    def test_5_routes(self):
        from ochecklist.urls import urlpatterns
        assert len(urlpatterns) == 5

    def test_toutes_les_noms_distincts(self):
        from ochecklist.urls import urlpatterns
        names = [p.name for p in urlpatterns if p.name]
        assert len(set(names)) == len(names)

    def test_noms_attendus(self):
        from ochecklist.urls import urlpatterns
        names = sorted([p.name for p in urlpatterns if p.name])
        assert names == sorted([
            'ochecklist_race_home',
            'ochecklist_clear_reports',
            'ochecklist_version',
            'ochecklist_report_detail',
            'ochecklist_runner_detail',
        ])


class TestUploadURLPatterns:
    """Routes courtes /o/<code> saisies dans l'application Android."""

    def test_deux_routes_avec_et_sans_slash(self):
        from ochecklist.upload_urls import urlpatterns
        assert len(urlpatterns) == 2

    def test_reverse_sans_slash(self):
        from ochecklist.upload_urls import urlpatterns
        assert urlpatterns[0].name == 'ochecklist_update'
        assert reverse('ochecklist_update', kwargs={'code': CODE}) == f'/o/{CODE}'
