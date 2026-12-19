"""Tests de l'endpoint MIP : authentification, curseur et XML."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from django.test import RequestFactory, override_settings

from meosmip.models import MipUpdate
from meosmip import views as mip_views
from meosmip.views import mip_updates
from results.models import STAT_DNS, STAT_OK


def _config(cid=42, api_key='cle-secrete'):
    return SimpleNamespace(cid=cid, api_key=api_key)


def _row(id, competitor_id=1, kind=MipUpdate.KIND_CARD, card='', status='',
         name=''):
    return SimpleNamespace(
        id=id, competitor_id=competitor_id, kind=kind, card=card,
        status=status, name=name,
    )


def _competitor(id=1, name='Alice', card='', bib='', cls=10, stat=STAT_OK):
    return SimpleNamespace(
        id=id, name=name, card=card, bib=bib, cls=cls, stat=stat,
    )


@pytest.fixture
def factory():
    return RequestFactory()


# ─── Authentification ─────────────────────────────────────────────────────────

class TestMipAuth:

    def test_url_secrete_valide(self, factory):
        config = _config()
        with patch('meosmip.views.CompetitionConfig') as MockConfig, \
             patch('meosmip.views.pending_updates', return_value=[]):
            MockConfig.objects.filter.return_value.first.return_value = config
            response = mip_updates(
                factory.get('/mip/cle-secrete/'), api_key='cle-secrete',
            )
        assert response.status_code == 200
        MockConfig.objects.filter.assert_called_once_with(api_key='cle-secrete')

    def test_url_secrete_inconnue(self, factory):
        with patch('meosmip.views.CompetitionConfig') as MockConfig:
            MockConfig.objects.filter.return_value.first.return_value = None
            response = mip_updates(
                factory.get('/mip/inconnue/'), api_key='inconnue',
            )
        assert response.status_code == 404

    def test_sans_pwd_retourne_401(self, factory):
        response = mip_updates(factory.get('/mip/'))
        assert response.status_code == 401

    def test_pwd_cle_api(self, factory):
        config = _config()
        with patch('meosmip.views.CompetitionConfig') as MockConfig, \
             patch('meosmip.views.pending_updates', return_value=[]):
            MockConfig.objects.filter.return_value.first.return_value = config
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='cle-secrete'),
            )
        assert response.status_code == 200

    def test_pwd_cle_api_competition_correspond(self, factory):
        config = _config(cid=42)
        with patch('meosmip.views.CompetitionConfig') as MockConfig, \
             patch('meosmip.views.pending_updates', return_value=[]):
            MockConfig.objects.filter.return_value.first.return_value = config
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='cle-secrete',
                            HTTP_COMPETITION='42'),
            )
        assert response.status_code == 200

    def test_pwd_cle_api_competition_differente(self, factory):
        config = _config(cid=42)
        with patch('meosmip.views.CompetitionConfig') as MockConfig:
            MockConfig.objects.filter.return_value.first.return_value = config
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='cle-secrete',
                            HTTP_COMPETITION='43'),
            )
        assert response.status_code == 403

    @override_settings(MOP_PASSWORD='mot-de-passe-global')
    def test_mot_de_passe_global_avec_competition(self, factory):
        config = _config(cid=42)
        with patch('meosmip.views.CompetitionConfig') as MockConfig, \
             patch('meosmip.views.pending_updates', return_value=[]):
            MockConfig.objects.filter.return_value.first.side_effect = [
                None, config,
            ]
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='mot-de-passe-global',
                            HTTP_COMPETITION='42'),
            )
        assert response.status_code == 200
        MockConfig.objects.filter.assert_any_call(cid=42)

    @override_settings(MOP_PASSWORD='mot-de-passe-global')
    def test_mot_de_passe_global_sans_competition(self, factory):
        with patch('meosmip.views.CompetitionConfig') as MockConfig:
            MockConfig.objects.filter.return_value.first.return_value = None
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='mot-de-passe-global'),
            )
        assert response.status_code == 400

    @override_settings(MOP_PASSWORD='mot-de-passe-global')
    def test_mot_de_passe_global_competition_invalide(self, factory):
        with patch('meosmip.views.CompetitionConfig') as MockConfig:
            MockConfig.objects.filter.return_value.first.return_value = None
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='mot-de-passe-global',
                            HTTP_COMPETITION='abc'),
            )
        assert response.status_code == 400

    @override_settings(MOP_PASSWORD='mot-de-passe-global')
    def test_mot_de_passe_global_course_inconnue(self, factory):
        with patch('meosmip.views.CompetitionConfig') as MockConfig:
            MockConfig.objects.filter.return_value.first.return_value = None
            response = mip_updates(
                factory.get('/mip/', HTTP_PWD='mot-de-passe-global',
                            HTTP_COMPETITION='99'),
            )
        assert response.status_code == 404

    def test_mot_de_passe_inconnu(self, factory):
        with patch('meosmip.views.CompetitionConfig') as MockConfig:
            MockConfig.objects.filter.return_value.first.return_value = None
            response = mip_updates(factory.get('/mip/', HTTP_PWD='faux'))
        assert response.status_code == 401


# ─── Curseur lastid ───────────────────────────────────────────────────────────

class TestMipLastid:

    def _call(self, factory, path='/mip/cle-secrete/', **headers):
        config = _config()
        with patch('meosmip.views.CompetitionConfig') as MockConfig, \
             patch('meosmip.views.pending_updates', return_value=[]) as mock_pending:
            MockConfig.objects.filter.return_value.first.return_value = config
            response = mip_updates(
                factory.get(path, **headers),
                api_key='cle-secrete',
            )
        return response, mock_pending

    def test_lastid_header(self, factory):
        response, mock_pending = self._call(factory, HTTP_LASTID='12')
        assert response.status_code == 200
        assert b'lastid="12"' in response.content
        mock_pending.assert_called_once_with(42, 12, limit=500)

    def test_lastid_query_param(self, factory):
        response, mock_pending = self._call(
            factory, path='/mip/cle-secrete/?lastid=7',
        )
        assert response.status_code == 200
        mock_pending.assert_called_once_with(42, 7, limit=500)

    def test_lastid_par_defaut_zero(self, factory):
        _, mock_pending = self._call(factory)
        mock_pending.assert_called_once_with(42, 0, limit=500)

    def test_lastid_invalide(self, factory):
        response, mock_pending = self._call(factory, HTTP_LASTID='abc')
        assert response.status_code == 400
        mock_pending.assert_not_called()

    def test_lastid_negatif(self, factory):
        response, mock_pending = self._call(factory, HTTP_LASTID='-3')
        assert response.status_code == 400
        mock_pending.assert_not_called()


# ─── Construction des entrées ─────────────────────────────────────────────────

class TestMipEntries:

    def _call(self, factory, rows, competitors):
        config = _config()
        with patch('meosmip.views.CompetitionConfig') as MockConfig, \
             patch('meosmip.views.Mopcompetitor') as MockComp, \
             patch('meosmip.views.pending_updates', return_value=rows), \
             patch('meosmip.views.mark_delivered') as mock_delivered:
            MockConfig.objects.filter.return_value.first.return_value = config
            MockComp.objects.filter.return_value = competitors
            response = mip_updates(
                factory.get('/mip/cle-secrete/'),
                api_key='cle-secrete',
            )
        return response, mock_delivered

    def test_status_dns(self, factory):
        rows = [_row(5, competitor_id=103, kind=MipUpdate.KIND_STATUS, status='NS')]
        competitor = _competitor(id=103, name='Hallman, Rutger', bib='101')
        response, mock_delivered = self._call(factory, rows, [competitor])
        content = response.content.decode()
        assert response.status_code == 200
        assert '<entry localId="103" classid="10">' in content
        assert '<name>Hallman, Rutger</name>' in content
        assert '<bib>101</bib>' in content
        assert '<status>NS</status>' in content
        assert 'lastid="5"' in content
        assert 'firstid="5"' in content
        mock_delivered.assert_called_once_with([5])

    def test_puce(self, factory):
        rows = [_row(5, competitor_id=7, kind=MipUpdate.KIND_CARD, card='456')]
        competitor = _competitor(id=7, card='123')
        response, _ = self._call(factory, rows, [competitor])
        content = response.content.decode()
        assert '<card>456</card>' in content
        assert '<status>' not in content

    def test_puce_deja_appliquee_filtree(self, factory):
        rows = [_row(5, competitor_id=7, kind=MipUpdate.KIND_CARD, card='0456')]
        competitor = _competitor(id=7, card='456')
        response, mock_delivered = self._call(factory, rows, [competitor])
        assert b'<entry' not in response.content
        assert b'lastid="5"' in response.content
        mock_delivered.assert_called_once_with([5])

    def test_dns_deja_applique_filtre(self, factory):
        rows = [_row(5, competitor_id=7, kind=MipUpdate.KIND_STATUS, status='NS')]
        competitor = _competitor(id=7, stat=STAT_DNS)
        response, _ = self._call(factory, rows, [competitor])
        assert b'<entry' not in response.content

    def test_ok_deja_applique_filtre(self, factory):
        rows = [_row(5, competitor_id=7, kind=MipUpdate.KIND_STATUS, status='OK')]
        competitor = _competitor(id=7, stat=STAT_OK)
        response, _ = self._call(factory, rows, [competitor])
        assert b'<entry' not in response.content

    def test_regroupement_par_concurrent(self, factory):
        rows = [
            _row(5, competitor_id=7, kind=MipUpdate.KIND_CARD, card='456'),
            _row(6, competitor_id=7, kind=MipUpdate.KIND_STATUS, status='NS'),
        ]
        competitor = _competitor(id=7)
        response, mock_delivered = self._call(factory, rows, [competitor])
        content = response.content.decode()
        assert content.count('<entry ') == 1
        assert '<card>456</card>' in content
        assert '<status>NS</status>' in content
        assert 'lastid="6"' in content
        assert 'firstid="5"' in content
        mock_delivered.assert_called_once_with([5, 6])

    def test_concurrent_absent_ignore(self, factory):
        rows = [_row(5, competitor_id=999, kind=MipUpdate.KIND_CARD, card='456')]
        response, mock_delivered = self._call(factory, rows, [])
        assert b'<entry' not in response.content
        assert b'lastid="5"' in response.content
        mock_delivered.assert_called_once_with([5])

    def test_derniere_valeur_gagne(self, factory):
        rows = [
            _row(5, competitor_id=7, kind=MipUpdate.KIND_CARD, card='456'),
            _row(6, competitor_id=7, kind=MipUpdate.KIND_CARD, card='789'),
        ]
        competitor = _competitor(id=7)
        response, _ = self._call(factory, rows, [competitor])
        content = response.content.decode()
        assert '<card>789</card>' in content
        assert '<card>456</card>' not in content

    def test_content_type(self, factory):
        rows = [_row(5, competitor_id=7, card='456')]
        response, _ = self._call(factory, rows, [_competitor(id=7)])
        assert response['Content-Type'] == 'text/xml; charset=utf-8'


class TestGroupRows:
    """_group_rows : regroupement par concurrent, dernière valeur conservée."""

    def test_garde_le_nom_de_la_ligne(self):
        rows = [
            _row(5, competitor_id=7, kind=MipUpdate.KIND_CARD, card='456',
                 name='Bob'),
            _row(6, competitor_id=7, kind=MipUpdate.KIND_STATUS, status='NS'),
        ]
        grouped = mip_views._group_rows(rows)
        assert grouped[7]['card'] == '456'
        assert grouped[7]['status'] == 'NS'
        assert grouped[7]['name'] == 'Bob'      # nom de la ligne conservé

    def test_sans_nom_laisse_vide(self):
        grouped = mip_views._group_rows([_row(5, name='')])
        assert grouped[1]['name'] == ''
