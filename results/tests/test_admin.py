"""
Tests pour l'admin Django de results (DB entièrement mockée via connection).
"""

from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from django.test import RequestFactory


def _make_admin():
    """Instancie CompetitionConfigAdmin avec le vrai modèle (sans DB)."""
    from results.admin import CompetitionConfigAdmin
    from results.models import CompetitionConfig
    return CompetitionConfigAdmin(CompetitionConfig, None)


# ─── _competition_name ────────────────────────────────────────────────────────

class TestCompetitionName:

    def _call(self, cid, row):
        from results.admin import _competition_name
        cur = MagicMock()
        cur.fetchone.return_value = row
        with patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            return _competition_name(cid)

    def test_nom_trouve(self):
        assert self._call(1, ('Championnat',)) == 'Championnat'

    def test_aucune_ligne_retourne_cid(self):
        assert self._call(7, None) == '7'


# ─── get_queryset / _name / _date / permissions ───────────────────────────────

class TestCompetitionConfigAdmin:

    def test_get_queryset_cree_configurations_manquantes(self):
        inst = _make_admin()
        cur = MagicMock()
        cur.fetchall.return_value = [(1,), (2,), (3,)]
        with patch('results.admin.CompetitionConfig') as MockConfig, \
             patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            MockConfig.objects.all.side_effect = [[MagicMock(cid=1)], 'final']
            inst.get_queryset(None)
            created = [c.kwargs['cid']
                       for c in MockConfig.objects.create.call_args_list]
            assert created == [2, 3]

    def test_get_queryset_aucune_creation_si_tout_existe(self):
        inst = _make_admin()
        cur = MagicMock()
        cur.fetchall.return_value = [(1,)]
        with patch('results.admin.CompetitionConfig') as MockConfig, \
             patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            MockConfig.objects.all.side_effect = [[MagicMock(cid=1)], MagicMock()]
            inst.get_queryset(None)
            MockConfig.objects.create.assert_not_called()

    def test_get_queryset_purge_configs_orphelines(self):
        inst = _make_admin()
        cur = MagicMock()
        cur.fetchall.return_value = [(1,), (2,)]
        with patch('results.admin.CompetitionConfig') as MockConfig, \
             patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            MockConfig.objects.all.side_effect = [
                [MagicMock(cid=1), MagicMock(cid=2), MagicMock(cid=3)],
                MagicMock(),
            ]
            inst.get_queryset(None)
            MockConfig.objects.create.assert_not_called()
            # La purge ne touche que les configs sans clé API
            # (une course créée depuis le site garde son secret)
            MockConfig.objects.filter.assert_called_once_with(
                cid__in={3}, api_key__isnull=True,
            )
            MockConfig.objects.filter.return_value.delete.assert_called_once_with()

    def test_get_queryset_pas_de_purge_si_aucune_orpheline(self):
        inst = _make_admin()
        cur = MagicMock()
        cur.fetchall.return_value = [(1,), (2,)]
        with patch('results.admin.CompetitionConfig') as MockConfig, \
             patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            MockConfig.objects.all.side_effect = [[MagicMock(cid=1), MagicMock(cid=2)], MagicMock()]
            inst.get_queryset(None)
            MockConfig.objects.filter.assert_not_called()

    def test_name_et_date(self):
        inst = _make_admin()
        cur = MagicMock()
        cur.fetchone.side_effect = [('Mon Comp',), ('2026-01-01',)]
        with patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            obj = MagicMock(cid=3)
            assert inst._name(obj) == 'Mon Comp'
            assert inst._date(obj) == '2026-01-01'

    def test_date_inconnue_tiret(self):
        inst = _make_admin()
        cur = MagicMock()
        cur.fetchone.return_value = None
        with patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            assert inst._date(MagicMock(cid=3)) == '—'

    def test_get_actions_uniquement_revoquer_liens(self):
        """L'action custom est proposée ; delete_selected est masqué."""
        from django.contrib.admin import site as admin_site
        from results.admin import CompetitionConfigAdmin
        from results.models import CompetitionConfig
        inst = CompetitionConfigAdmin(CompetitionConfig, admin_site)
        request = RequestFactory().get('/admin/results/competitionconfig/')
        actions = inst.get_actions(request)
        assert 'revoke_manage_links' in actions
        # has_delete_permission → False : l'action de suppression est retirée
        assert 'delete_selected' not in actions

    def test_revoke_manage_links_action(self):
        """L'action révoque le jeton (manage_token → NULL), clé API intacte."""
        from results.admin import CompetitionConfigAdmin
        from results.models import CompetitionConfig
        inst = CompetitionConfigAdmin(CompetitionConfig, None)
        request = RequestFactory().post(
            '/admin/results/competitionconfig/',
            {'action': 'revoke_manage_links', '_selected_action': ['1']},
        )
        queryset = MagicMock()
        with patch.object(CompetitionConfigAdmin, 'message_user') as mock_msg:
            inst.revoke_manage_links(request, queryset)
        queryset.filter.assert_called_once_with(manage_token__isnull=False)
        queryset.filter.return_value.update.assert_called_once_with(
            manage_token=None,
        )
        mock_msg.assert_called_once()

    def test_has_delete_permission_false(self):
        inst = _make_admin()
        assert inst.has_delete_permission(None) is False

    def test_form_admin_accepte_les_fieldsets(self):
        """created_at (auto_now_add) doit être readonly, sinon FieldError."""
        from results.admin import CompetitionConfigAdmin
        from results.models import CompetitionConfig
        inst = CompetitionConfigAdmin(CompetitionConfig, None)
        request = RequestFactory().get(
            '/admin/results/competitionconfig/5/change/'
        )
        with patch(
            'results.admin.Mopcompetition',
        ):
            form_class = inst.get_form(
                request, obj=CompetitionConfig(cid=5), change=True,
            )
        assert 'created_at' not in form_class.base_fields
        assert 'organizer' in form_class.base_fields
        assert 'homepage' in form_class.base_fields
        assert 'livelox' in form_class.base_fields
        assert 'logo' in form_class.base_fields
        assert 'remove_logo' not in form_class.base_fields
        assert inst.fieldsets[1][1]['fields'] == (
            'organizer', 'homepage', 'livelox', 'logo',
        )
        assert inst.fieldsets[1][1]['classes'] == ('co-race-info',)


# ─── Formulaire admin : livelox / logo (champs de mopCompetition) ─────────────

class TestCompetitionConfigAdminForm:

    def _form(self, competition, data=None, files=None):
        from results.admin import CompetitionConfigAdminForm
        from results.models import CompetitionConfig
        with patch('results.admin.Mopcompetition') as MockCompetition:
            MockCompetition.objects.filter.return_value.first.return_value = (
                competition
            )
            form = CompetitionConfigAdminForm(
                data=data, files=files,
                instance=CompetitionConfig(cid=5),
            )
        return form, MockCompetition

    def test_initial_organizer_homepage_livelox_et_lien_logo_actuel(self):
        competition = MagicMock(
            organizer='COCS 73',
            homepage='https://club.example',
            livelox='https://livelox.example/42',
            logo='logo-abc123.png',
        )
        form, MockCompetition = self._form(competition)

        MockCompetition.objects.filter.assert_called_once_with(cid=5, id=1)
        assert form.initial['organizer'] == 'COCS 73'
        assert form.initial['homepage'] == 'https://club.example'
        assert form.initial['livelox'] == 'https://livelox.example/42'
        help_text = str(form.fields['logo'].help_text)
        assert 'logo-abc123.png' in help_text
        assert '/org_logo/logo-abc123.png' in help_text
        assert '<img' in help_text

    def test_sans_ligne_mopcompetition(self):
        form, _ = self._form(None)
        assert form._competition is None
        assert form.initial.get('organizer', '') == ''
        assert form.initial.get('homepage', '') == ''
        assert form.initial.get('livelox', '') == ''

    @patch('results.admin.delete_org_logo')
    def test_save_livelox_seul(self, mock_delete):
        competition = MagicMock(
            organizer='', homepage='', livelox='', logo='',
        )
        form, MockCompetition = self._form(competition)
        form.cleaned_data = {
            'organizer': '',
            'homepage': '',
            'livelox': 'https://livelox.example/99',
            'logo': None,
        }

        with patch('results.admin.Mopcompetition', MockCompetition):
            form.save_competition_fields()

        MockCompetition.objects.filter.return_value.update.assert_called_once_with(
            livelox='https://livelox.example/99',
        )
        mock_delete.assert_not_called()

    @patch('results.admin.delete_org_logo')
    def test_save_organizer_seul(self, mock_delete):
        competition = MagicMock(
            organizer='Ancien club', homepage='', livelox='', logo='',
        )
        form, MockCompetition = self._form(competition)
        form.cleaned_data = {
            'organizer': 'Echo 73',
            'homepage': '',
            'livelox': '',
            'logo': None,
        }

        with patch('results.admin.Mopcompetition', MockCompetition):
            form.save_competition_fields()

        MockCompetition.objects.filter.return_value.update.assert_called_once_with(
            organizer='Echo 73',
        )
        mock_delete.assert_not_called()

    @patch('results.admin.delete_org_logo')
    def test_save_homepage_seul(self, mock_delete):
        competition = MagicMock(
            organizer='', homepage='https://ancien.example',
            livelox='', logo='',
        )
        form, MockCompetition = self._form(competition)
        form.cleaned_data = {
            'organizer': '',
            'homepage': 'https://nouveau.example',
            'livelox': '',
            'logo': None,
        }

        with patch('results.admin.Mopcompetition', MockCompetition):
            form.save_competition_fields()

        MockCompetition.objects.filter.return_value.update.assert_called_once_with(
            homepage='https://nouveau.example',
        )
        mock_delete.assert_not_called()

    @patch('results.admin.delete_org_logo')
    @patch('results.admin.save_org_logo', return_value='logo-new.png')
    def test_save_nouveau_logo_remplace_l_ancien(self, mock_save, mock_delete):
        from django.core.files.uploadedfile import SimpleUploadedFile
        competition = MagicMock(
            organizer='', homepage='', livelox='', logo='logo-old.png',
        )
        form, MockCompetition = self._form(competition)
        upload = SimpleUploadedFile('club.png', b'\x89PNG\r\n\x1a\nx')
        form.cleaned_data = {
            'organizer': '',
            'homepage': '',
            'livelox': '',
            'logo': upload,
        }

        with patch('results.admin.Mopcompetition', MockCompetition):
            form.save_competition_fields()

        mock_save.assert_called_once_with(upload)
        MockCompetition.objects.filter.return_value.update.assert_called_once_with(
            logo='logo-new.png',
        )
        mock_delete.assert_called_once_with('logo-old.png')

    def test_save_sans_changement_ne_touche_pas_a_la_base(self):
        competition = MagicMock(
            organizer='COCS 73',
            homepage='https://club.example',
            livelox='https://livelox.example/42', logo='logo-old.png',
        )
        form, MockCompetition = self._form(competition)
        form.cleaned_data = {
            'organizer': 'COCS 73',
            'homepage': 'https://club.example',
            'livelox': 'https://livelox.example/42',
            'logo': None,
        }

        form.save_competition_fields()

        MockCompetition.objects.filter.return_value.update.assert_not_called()

    def test_save_sans_competition_ne_touche_pas_a_la_base(self):
        form, MockCompetition = self._form(None)
        form.cleaned_data = {
            'organizer': 'Club',
            'homepage': 'https://x.example',
            'livelox': 'https://x.example',
            'logo': None,
        }

        form.save_competition_fields()

        MockCompetition.objects.filter.assert_called_once()
        MockCompetition.objects.filter.return_value.update.assert_not_called()

    def test_fieldset_affiche_l_apercu_et_les_champs_course(self):
        from django.contrib.admin.helpers import Fieldset
        from django.template.loader import render_to_string
        from results.models import CompetitionConfig

        competition = MagicMock(
            organizer='COCS 73',
            homepage='https://club.example',
            livelox='https://livelox.example/42',
            logo='logo-abc.png',
        )
        form, _ = self._form(competition)
        fieldset = Fieldset(
            form, name="Informations de la course",
            fields=['organizer', 'homepage', 'livelox', 'logo'],
            classes=('co-race-info',),
        )
        html = render_to_string(
            'admin/results/competitionconfig/fieldset.html',
            {
                'fieldset': fieldset,
                'heading_level': 2,
                'prefix': 'fieldset',
                'id_prefix': 0,
                'id_suffix': 1,
                'competition_logo': 'logo-abc.png',
            },
        )
        assert 'name="organizer"' in html
        assert 'name="homepage"' in html
        assert 'name="livelox"' in html
        assert 'name="logo"' in html
        assert 'value="COCS 73"' in html
        assert 'value="https://club.example"' in html
        assert '<img src="/org_logo/logo-abc.png"' in html

    def test_fieldset_course_contient_le_bouton_supprimer_logo(self):
        from django.contrib.admin.helpers import Fieldset
        from django.template.loader import render_to_string
        from results.admin import CompetitionConfigAdminForm
        from results.models import CompetitionConfig

        form = CompetitionConfigAdminForm(instance=CompetitionConfig())
        fieldset = Fieldset(
            form, name="Informations de la course",
            fields=['organizer', 'homepage', 'livelox', 'logo'],
            classes=('co-race-info',),
        )
        context = {
            'fieldset': fieldset,
            'heading_level': 2,
            'prefix': 'fieldset',
            'id_prefix': 0,
            'id_suffix': 1,
        }

        html = render_to_string(
            'admin/results/competitionconfig/fieldset.html',
            {**context, 'competition_logo': 'logo-abc.png'},
        )
        assert 'name="homepage"' in html
        assert 'name="livelox"' in html
        assert 'name="logo"' in html
        assert 'name="_delete_logo"' in html
        assert 'Supprimer le logo local' in html

        html = render_to_string(
            'admin/results/competitionconfig/fieldset.html',
            {**context, 'competition_logo': ''},
        )
        assert 'name="_delete_logo"' not in html

    def test_save_model_appelle_le_report_des_champs_course(self):
        from results.admin import CompetitionConfigAdmin
        from results.models import CompetitionConfig
        inst = CompetitionConfigAdmin(CompetitionConfig, None)
        form = MagicMock()
        request = RequestFactory().post('/change/5/')
        obj = MagicMock(cid=5)
        with patch('django.contrib.admin.options.ModelAdmin.save_model') as mock_super:
            inst.save_model(request, obj, form, change=True)
        mock_super.assert_called_once_with(request, obj, form, True)
        form.save_competition_fields.assert_called_once_with()

    def test_save_model_sans_methode_sur_le_formulaire_inline(self):
        """Le formulaire list_editable n'a pas save_competition_fields.

        Sans le garde-fou de save_model, l'enregistrement depuis la liste
        (gel/visibilité) levait AttributeError → 500.
        """
        from results.admin import CompetitionConfigAdmin
        from results.models import CompetitionConfig
        inst = CompetitionConfigAdmin(CompetitionConfig, None)
        request = RequestFactory().post('/admin/results/competitionconfig/')
        form = inst.get_changelist_form(request)()
        assert not hasattr(form, 'save_competition_fields')

        obj = MagicMock(cid=5)
        with patch('django.contrib.admin.options.ModelAdmin.save_model') as mock_super:
            inst.save_model(request, obj, form, change=True)
        mock_super.assert_called_once_with(request, obj, form, True)

    def test_change_list_renomme_le_bouton_ajouter(self):
        """Le changelist surcharge le libellé « Ajouter configuration… »."""
        from django.template.loader import get_template
        template = get_template(
            'admin/results/competitionconfig/change_list.html'
        )
        assert template.origin.name.endswith(
            'results/templates/admin/results/competitionconfig/change_list.html'
        )
        source = Path(template.origin.name).read_text(encoding='utf-8')
        assert '{% translate "Ajouter une compétition" %}' in source

    def test_submit_line_place_la_suppression_dans_la_barre(self):
        """Le bouton de suppression est dans la barre des boutons standards."""
        from types import SimpleNamespace
        from django.template.loader import get_template, render_to_string
        from results.models import CompetitionConfig

        template = get_template(
            'admin/results/competitionconfig/submit_line.html'
        )
        assert template.origin.name.endswith(
            'results/templates/admin/results/competitionconfig/submit_line.html'
        )

        def rendu(change):
            return render_to_string(
                'admin/results/competitionconfig/submit_line.html',
                {
                    'show_save': True,
                    'show_save_as_new': False,
                    'show_save_and_add_another': True,
                    'show_save_and_continue': True,
                    'show_close': False,
                    'show_delete_link': False,
                    'change': change,
                    'original': SimpleNamespace(pk=5) if change else None,
                    'opts': CompetitionConfig._meta,
                },
            )

        html = rendu(change=True)
        assert html.count('<div class="submit-row">') == 1
        assert 'name="_save"' in html
        assert 'name="_delete_mop_data"' in html

        # Page d'ajout : rien à supprimer, le bouton disparaît.
        html = rendu(change=False)
        assert 'name="_save"' in html
        assert 'name="_delete_mop_data"' not in html


# ─── changeform_view ──────────────────────────────────────────────────────────

class TestChangeformView:

    @pytest.fixture(autouse=True)
    def _allow_change_permission(self):
        with patch(
            'results.admin.CompetitionConfigAdmin.has_change_permission',
            return_value=True,
        ):
            yield

    @patch('results.admin.reverse')
    @patch('results.admin.messages')
    def test_delete_mop_data_post(self, mock_messages, mock_reverse):
        from results.admin import CompetitionConfigAdmin, MEOS_TABLES
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        cur = MagicMock()
        request = RequestFactory().post('/change/1/', {'_delete_mop_data': '1'})
        request._dont_enforce_csrf_checks = True
        obj = MagicMock(cid=5)
        mock_reverse.return_value = '/admin/results/competitionconfig/'
        with patch.object(CompetitionConfigAdmin, 'get_object', return_value=obj), \
             patch.object(CompetitionConfigAdmin, 'message_user') as mock_msg, \
             patch('results.admin.CompetitionConfig') as MockConfig, \
             patch('results.admin.mip_services.delete_race_data') as mock_mip, \
             patch('results.admin.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            response = inst.changeform_view(request, object_id='5')
        assert cur.execute.call_count == len(MEOS_TABLES) + 1  # +1: nom de compétition (message)
        deletes = [c[0][0] for c in cur.execute.call_args_list if 'DELETE' in c[0][0]]
        assert len(deletes) == len(MEOS_TABLES)
        assert any('mopCompetition' in sql for sql in deletes)
        mock_mip.assert_called_once_with(5)
        MockConfig.objects.filter.assert_called_once_with(cid=5)
        MockConfig.objects.filter.return_value.delete.assert_called_once_with()
        mock_msg.assert_called_once()
        assert response.status_code == 302

    @patch('results.admin.delete_org_logo')
    @patch('results.admin.reverse')
    @patch('results.admin.messages')
    def test_delete_logo_post(self, mock_messages, mock_reverse, mock_delete):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().post('/change/5/', {'_delete_logo': '1'})
        request._dont_enforce_csrf_checks = True
        obj = MagicMock(cid=5, pk=5)
        mock_reverse.return_value = '/admin/results/competitionconfig/5/change/'
        competition = MagicMock(logo='logo-old.png')
        with patch.object(CompetitionConfigAdmin, 'get_object', return_value=obj), \
             patch.object(CompetitionConfigAdmin, 'message_user') as mock_msg, \
             patch('results.admin.Mopcompetition') as MockCompetition:
            MockCompetition.objects.filter.return_value.first.return_value = (
                competition
            )
            response = inst.changeform_view(request, object_id='5')
        MockCompetition.objects.filter.return_value.update.assert_called_once_with(
            logo='',
        )
        mock_delete.assert_called_once_with('logo-old.png')
        mock_msg.assert_called_once()
        assert response.status_code == 302

    @patch('results.admin.delete_org_logo')
    @patch('results.admin.reverse')
    @patch('results.admin.messages')
    def test_delete_logo_sans_logo(self, mock_messages, mock_reverse, mock_delete):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().post('/change/5/', {'_delete_logo': '1'})
        request._dont_enforce_csrf_checks = True
        obj = MagicMock(cid=5, pk=5)
        mock_reverse.return_value = '/admin/results/competitionconfig/5/change/'
        competition = MagicMock(logo='')
        with patch.object(CompetitionConfigAdmin, 'get_object', return_value=obj), \
             patch.object(CompetitionConfigAdmin, 'message_user') as mock_msg, \
             patch('results.admin.Mopcompetition') as MockCompetition:
            MockCompetition.objects.filter.return_value.first.return_value = (
                competition
            )
            response = inst.changeform_view(request, object_id='5')
        MockCompetition.objects.filter.return_value.update.assert_not_called()
        mock_delete.assert_not_called()
        mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_get_ajoute_le_logo_au_contexte(self):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().get('/change/5/')
        obj = MagicMock(cid=5)
        competition = MagicMock(logo='logo-old.png')
        with patch.object(CompetitionConfigAdmin, 'get_object', return_value=obj), \
             patch('results.admin.Mopcompetition') as MockCompetition, \
             patch('results.admin.MipRaceConfig') as MockMipConfig, \
             patch('results.admin.MipUpdate') as MockMipUpdate, \
             patch('django.contrib.admin.options.ModelAdmin.changeform_view') as mock_super:
            MockCompetition.objects.filter.return_value.first.return_value = (
                competition
            )
            MockMipConfig.objects.filter.return_value.first.return_value = None
            MockMipUpdate.objects.filter.return_value.count.return_value = 0
            mock_super.return_value = 'super-get'
            inst.changeform_view(request, object_id='5')
        context = mock_super.call_args.args[3]
        assert context['competition_logo'] == 'logo-old.png'
        assert context['show_mip_panel'] is True
        assert context['mip_url'].startswith('http://testserver/mip/')
        assert context['mip_pending_count'] == 0

    def test_post_sans_flag_delegue_super(self):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().post('/change/5', {})
        request._dont_enforce_csrf_checks = True
        with patch.object(CompetitionConfigAdmin, 'get_object', return_value=MagicMock(cid=1)), \
             patch('results.admin.Mopcompetition') as MockCompetition, \
             patch('results.admin.MipRaceConfig') as MockMipConfig, \
             patch('results.admin.MipUpdate') as MockMipUpdate, \
             patch('django.contrib.admin.options.ModelAdmin.changeform_view') as mock_super:
            MockCompetition.objects.filter.return_value.first.return_value = None
            MockMipConfig.objects.filter.return_value.first.return_value = None
            MockMipUpdate.objects.filter.return_value.count.return_value = 0
            mock_super.return_value = 'super-result'
            result = inst.changeform_view(request, object_id='5')
        assert result == 'super-result'

    def test_get_delegue_super(self):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().get('/change/5/')
        with patch.object(CompetitionConfigAdmin, 'get_object', return_value=MagicMock(cid=1)), \
             patch('results.admin.Mopcompetition') as MockCompetition, \
             patch('results.admin.MipRaceConfig') as MockMipConfig, \
             patch('results.admin.MipUpdate') as MockMipUpdate, \
             patch('django.contrib.admin.options.ModelAdmin.changeform_view') as mock_super:
            MockCompetition.objects.filter.return_value.first.return_value = None
            MockMipConfig.objects.filter.return_value.first.return_value = None
            MockMipUpdate.objects.filter.return_value.count.return_value = 0
            mock_super.return_value = 'super-get'
            result = inst.changeform_view(request, object_id='5')
        assert result == 'super-get'

# ─── Panneau MIP / O'checklist de la fiche course ────────────────────────────

class TestMipContext:

    _UNSET = object()

    def _call(self, obj, mip_config=_UNSET):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        request = RequestFactory().get('/admin/results/competitionconfig/5/change/')
        if mip_config is self._UNSET:
            mip_config = MagicMock(relay_dns=False)
        with patch('results.admin.MipRaceConfig') as MockConfig, \
             patch('results.admin.MipUpdate') as MockUpdate:
            MockConfig.objects.filter.return_value.first.return_value = mip_config
            MockUpdate.objects.filter.return_value.count.return_value = 3
            context = inst._mip_context(request, obj)
        self.MockConfig = MockConfig
        self.MockUpdate = MockUpdate
        return context

    def test_liens_et_etat_avec_tous_les_secrets(self):
        from types import SimpleNamespace
        obj = SimpleNamespace(
            cid=5,
            api_key='key123',
            manage_token='manage-token',
            ochecklist_token='page-token',
            ochecklist_code='abcd2345',
        )
        mip_config = MagicMock(relay_dns=True)
        context = self._call(obj, mip_config=mip_config)
        assert context['show_mip_panel'] is True
        assert context['mip_url'] == 'http://testserver/mip/key123/'
        assert context['mip_has_key'] is True
        assert context['manage_url'] == (
            'http://testserver/gestion-course/manage-token/'
        )
        assert context['ochecklist_url'] == (
            'http://testserver/ochecklist/page-token/'
        )
        assert context['ochecklist_update_url'] == (
            'http://testserver/o/abcd2345'
        )
        assert context['mip_config'] is mip_config
        assert context['mip_relay_dns'] is True
        assert context['mip_pending_count'] == 3
        assert context['mip_config_admin_url'] == (
            '/admin/meosmip/mipraceconfig/5/change/'
        )
        assert 'meosmip/mipupdate' in context['mip_updates_admin_url']
        assert '?cid__exact=5' in context['mip_updates_admin_url']

    def test_lien_creation_quand_la_configuration_manque(self):
        from types import SimpleNamespace
        obj = SimpleNamespace(
            cid=7, api_key=None, manage_token=None,
            ochecklist_token=None, ochecklist_code=None,
        )
        context = self._call(obj, mip_config=None)
        assert context['mip_config'] is None
        assert context['mip_relay_dns'] is False
        assert context['mip_config_admin_url'] == (
            '/admin/meosmip/mipraceconfig/add/?cid=7'
        )

    def test_url_generique_sans_cle_api_et_secrets_absents(self):
        from types import SimpleNamespace
        obj = SimpleNamespace(
            cid=7, api_key=None, manage_token=None,
            ochecklist_token=None, ochecklist_code=None,
        )
        context = self._call(obj)
        assert context['mip_url'] == 'http://testserver/mip/'
        assert context['mip_has_key'] is False
        assert context['manage_url'] == ''
        assert context['ochecklist_url'] == ''
        assert context['ochecklist_update_url'] == ''

    def test_file_mip_ne_compte_que_les_mises_a_jour_en_attente(self):
        from types import SimpleNamespace
        self._call(SimpleNamespace(cid=9, api_key=None))
        self.MockUpdate.objects.filter.assert_called_once_with(
            cid=9, delivered_at__isnull=True,
        )


class TestMipActions:

    def _admin(self):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        return inst

    def test_regenerate_api_keys(self):
        inst = self._admin()
        request = RequestFactory().post('/admin/results/competitionconfig/')
        configs = [MagicMock(cid=1), MagicMock(cid=2)]
        with patch('results.admin.regenerate_api_key') as mock_regen, \
             patch.object(inst, 'message_user') as mock_msg:
            inst.regenerate_api_keys(request, configs)
        assert mock_regen.call_count == 2
        mock_msg.assert_called_once()

    def test_regenerate_ochecklist_access(self):
        inst = self._admin()
        request = RequestFactory().post('/admin/results/competitionconfig/')
        configs = [MagicMock(cid=1)]
        with patch(
            'results.admin.regenerate_ochecklist_credentials'
        ) as mock_regen, patch(
            'results.admin.mip_services.ensure_race_config',
        ) as mock_ensure, patch.object(inst, 'message_user') as mock_msg:
            inst.regenerate_ochecklist_access(request, configs)
        mock_regen.assert_called_once_with(configs[0])
        mock_ensure.assert_called_once_with(1)
        mock_msg.assert_called_once()

    def test_delete_mip_config(self):
        inst = self._admin()
        request = RequestFactory().post('/admin/results/competitionconfig/')
        queryset = MagicMock()
        queryset.values_list.return_value = [1, 2]
        with patch('results.admin.mip_services.delete_race_data') as mock_delete, \
             patch.object(inst, 'message_user') as mock_msg:
            inst.delete_mip_config(request, queryset)
        assert [c.args[0] for c in mock_delete.call_args_list] == [1, 2]
        mock_msg.assert_called_once()

    def test_actions_declarees(self):
        from results.admin import CompetitionConfigAdmin
        assert 'regenerate_api_keys' in CompetitionConfigAdmin.actions
        assert 'regenerate_ochecklist_access' in CompetitionConfigAdmin.actions
        assert 'delete_mip_config' in CompetitionConfigAdmin.actions


class TestMipChangeformActions:

    @pytest.fixture(autouse=True)
    def _allow_change_permission(self):
        with patch(
            'results.admin.CompetitionConfigAdmin.has_change_permission',
            return_value=True,
        ):
            yield

    def _call(self, flag, obj=None, value='1'):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        obj = obj or MagicMock(cid=5, pk=5)
        request = RequestFactory().post('/change/5/', {flag: value})
        request._dont_enforce_csrf_checks = True
        with patch.object(inst, 'get_object', return_value=obj), \
             patch.object(inst, 'message_user') as mock_msg:
            response = inst.changeform_view(request, object_id='5')
        self.obj = obj
        self.mock_msg = mock_msg
        return response

    def test_regenerate_api_key(self):
        with patch('results.admin.regenerate_api_key') as mock_action:
            response = self._call('_regenerate_api_key')
        mock_action.assert_called_once_with(self.obj)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_generate_manage_token(self):
        with patch('results.admin.ensure_manage_token') as mock_action:
            response = self._call('_generate_manage_token')
        mock_action.assert_called_once_with(self.obj)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_regenerate_manage_token(self):
        with patch('results.admin.regenerate_manage_token') as mock_action:
            response = self._call('_regenerate_manage_token')
        mock_action.assert_called_once_with(self.obj)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_generate_ochecklist(self):
        with patch('results.admin.ensure_ochecklist_credentials') as mock_action, \
             patch('results.admin.mip_services.ensure_race_config') as mock_ensure:
            response = self._call('_generate_ochecklist')
        mock_action.assert_called_once_with(self.obj)
        mock_ensure.assert_called_once_with(5)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_regenerate_ochecklist(self):
        with patch(
            'results.admin.regenerate_ochecklist_credentials'
        ) as mock_action, patch(
            'results.admin.mip_services.ensure_race_config',
        ) as mock_ensure:
            response = self._call('_regenerate_ochecklist')
        mock_action.assert_called_once_with(self.obj)
        mock_ensure.assert_called_once_with(5)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_active_le_relais_dns(self):
        with patch(
            'results.admin.mip_services.set_relay_dns'
        ) as mock_set, patch(
            'meosmip.relay.on_relay_dns_toggled'
        ) as mock_toggle:
            response = self._call('_toggle_relay_dns', value='1')
        mock_set.assert_called_once_with(5, True)
        mock_toggle.assert_called_once_with(5, True)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_desactive_le_relais_dns(self):
        with patch(
            'results.admin.mip_services.set_relay_dns'
        ) as mock_set, patch(
            'meosmip.relay.on_relay_dns_toggled'
        ) as mock_toggle:
            response = self._call('_toggle_relay_dns', value='0')
        mock_set.assert_called_once_with(5, False)
        mock_toggle.assert_called_once_with(5, False)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302

    def test_echec_du_relais_dns_est_journalise(self):
        with patch('results.admin.mip_services.set_relay_dns'), patch(
            'meosmip.relay.on_relay_dns_toggled',
            side_effect=RuntimeError('boom'),
        ), patch('results.admin.logger') as mock_logger:
            response = self._call('_toggle_relay_dns')
        mock_logger.exception.assert_called_once()
        assert response.status_code == 302

    def test_delete_mip_config(self):
        with patch('results.admin.mip_services.delete_race_data') as mock_action:
            response = self._call('_delete_mip_config')
        mock_action.assert_called_once_with(5)
        self.mock_msg.assert_called_once()
        assert response.status_code == 302


class TestSaveModelCredentials:

    def _call(self, change, obj):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().post('/admin/results/competitionconfig/add/')
        form = MagicMock()
        with patch(
            'django.contrib.admin.options.ModelAdmin.save_model'
        ) as mock_super, patch(
            'results.admin.mip_services.ensure_race_config',
        ) as mock_ensure:
            inst.save_model(request, obj, form, change)
        self.mock_super = mock_super
        self.mock_ensure = mock_ensure
        return form

    def test_course_creee_dans_admin_recoit_tous_les_secrets(self):
        from types import SimpleNamespace
        obj = SimpleNamespace(
            cid=12, api_key=None, manage_token=None,
            ochecklist_token=None, ochecklist_code=None,
        )
        with patch(
            'results.admin.generate_race_secret',
            side_effect=['key', 'manage', 'page'],
        ) as mock_secret, patch(
            'results.admin.generate_ochecklist_code',
            return_value='code1234',
        ) as mock_code:
            form = self._call(change=False, obj=obj)
        assert obj.api_key == 'key'
        assert obj.manage_token == 'manage'
        assert obj.ochecklist_token == 'page'
        assert obj.ochecklist_code == 'code1234'
        assert mock_secret.call_count == 3
        mock_code.assert_called_once_with()
        self.mock_ensure.assert_called_once_with(12)
        form.save_competition_fields.assert_called_once_with()

    def test_course_modifiee_ne_regenere_pas_les_secrets(self):
        from types import SimpleNamespace
        obj = SimpleNamespace(
            cid=12, api_key='key', manage_token='manage',
            ochecklist_token='page', ochecklist_code='code1234',
        )
        with patch('results.admin.generate_race_secret') as mock_secret, \
             patch('results.admin.generate_ochecklist_code') as mock_code:
            self._call(change=True, obj=obj)
        mock_secret.assert_not_called()
        mock_code.assert_not_called()
        self.mock_ensure.assert_not_called()

    def test_secrets_existants_conserves(self):
        from results.admin import CompetitionConfigAdmin
        from types import SimpleNamespace
        obj = SimpleNamespace(
            cid=12, api_key='key', manage_token=None,
            ochecklist_token='page', ochecklist_code=None,
        )
        with patch(
            'results.admin.generate_race_secret', return_value='nouveau',
        ) as mock_secret, patch(
            'results.admin.generate_ochecklist_code',
            return_value='nouveaucode',
        ) as mock_code:
            CompetitionConfigAdmin._generate_missing_credentials(obj)
        assert obj.api_key == 'key'
        assert obj.manage_token == 'nouveau'
        assert obj.ochecklist_token == 'page'
        assert obj.ochecklist_code == 'nouveaucode'
        mock_secret.assert_called_once_with()
        mock_code.assert_called_once_with()


class TestMipPanelTemplate:

    def _render(self, **overrides):
        from django.template.loader import render_to_string
        context = {
            'manage_url': 'https://exemple.test/gestion-course/tok/',
            'ochecklist_url': 'https://exemple.test/ochecklist/tok/',
            'ochecklist_update_url': 'https://exemple.test/o/abcd2345',
            'mip_url': 'https://exemple.test/mip/key/',
            'mip_has_key': True,
            'mip_config': None,
            'mip_relay_dns': False,
            'mip_pending_count': 2,
            'mip_config_admin_url': '/admin/meosmip/mipraceconfig/add/?cid=5',
            'mip_updates_admin_url': '/admin/meosmip/mipupdate/?cid__exact=5',
        }
        context.update(overrides)
        return render_to_string(
            'admin/results/competitionconfig/_mip_panel.html', context,
        )

    def test_affiche_les_liens_et_les_actions(self):
        html = self._render()
        assert 'https://exemple.test/gestion-course/tok/' in html
        assert 'https://exemple.test/ochecklist/tok/' in html
        assert 'https://exemple.test/o/abcd2345' in html
        assert 'https://exemple.test/mip/key/' in html
        assert '<code class="co-mip-code">https://exemple.test/mip/key/</code>' in html
        assert 'href="https://exemple.test/mip/key/"' not in html
        assert '2 mises à jour en attente' in html
        assert 'name="_regenerate_api_key"' in html
        assert 'name="_regenerate_manage_token"' in html
        assert 'name="_regenerate_ochecklist"' in html
        assert 'name="_toggle_relay_dns"' in html
        assert 'Activer le relais DNS' in html
        assert 'name="_delete_mip_config"' in html
        assert 'name="_generate_manage_token"' not in html
        assert 'name="_generate_ochecklist"' not in html
        assert 'Créer dans l' in html
        # Boutons alignés sur la barre d'enregistrement : les actions vertes
        # sont des <input type="submit"> natifs, la suppression utilise le
        # même style rouge que « Supprimer la compétition ».
        assert '<input type="submit" name="_regenerate_manage_token"' in html
        assert '<input type="submit" name="_regenerate_ochecklist"' in html
        assert '<input type="submit" name="_regenerate_api_key"' in html
        assert (
            '<input type="submit" name="_delete_mip_config" '
            'class="co-danger-btn"'
        ) in html

    def test_propose_la_generation_des_acces_absents(self):
        html = self._render(
            manage_url='', ochecklist_url='', ochecklist_update_url='',
            mip_has_key=False,
        )
        assert 'name="_generate_manage_token"' in html
        assert 'name="_generate_ochecklist"' in html
        assert 'name="_regenerate_manage_token"' not in html
        assert 'name="_regenerate_ochecklist"' not in html
        assert 'Générer la clé API' in html
        assert 'Régénérer la clé API' not in html
        assert 'URL générique' in html

    def test_marque_la_configuration_configuree(self):
        html = self._render(
            mip_config=MagicMock(), mip_relay_dns=True,
            mip_config_admin_url='/admin/meosmip/mipraceconfig/5/change/',
        )
        assert 'Configurée' in html
        assert 'Ouvrir dans l' in html
        assert 'Désactiver le relais DNS' in html


class TestChangeformPermissions:

    def test_action_sans_jeton_csrf_est_refusee(self):
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().post(
            '/change/5/', {'_delete_mip_config': '1'},
        )
        obj = MagicMock(cid=5, pk=5)
        with patch.object(inst, 'get_object', return_value=obj), \
             patch.object(
                 inst, 'has_change_permission', return_value=True,
             ), patch(
                 'results.admin.mip_services.delete_race_data',
             ) as mock_delete:
            response = inst.changeform_view(request, object_id='5')
        assert response.status_code == 403
        mock_delete.assert_not_called()

    def test_action_refusee_sans_permission_de_modification(self):
        from django.core.exceptions import PermissionDenied
        from results.admin import CompetitionConfigAdmin
        inst = CompetitionConfigAdmin.__new__(CompetitionConfigAdmin)
        inst.model = MagicMock()
        request = RequestFactory().post(
            '/change/5/', {'_delete_mip_config': '1'},
        )
        request._dont_enforce_csrf_checks = True
        obj = MagicMock(cid=5, pk=5)
        with patch.object(inst, 'get_object', return_value=obj), \
             patch.object(
                 inst, 'has_change_permission', return_value=False,
             ), patch(
                 'results.admin.mip_services.delete_race_data',
             ) as mock_delete:
            with pytest.raises(PermissionDenied):
                inst.changeform_view(request, object_id='5')
        mock_delete.assert_not_called()
