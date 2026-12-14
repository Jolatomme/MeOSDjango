import logging

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.utils.translation import gettext, gettext_lazy
from django.views.decorators.csrf import csrf_protect

from meosmip import services as mip_services
from meosmip.models import MipRaceConfig, MipUpdate

from .forms import validate_org_logo
from .models import CompetitionConfig, MeosTutorial, Mopcompetition
from .services import (
    delete_org_logo, ensure_manage_token, ensure_ochecklist_credentials,
    regenerate_api_key, regenerate_manage_token,
    regenerate_ochecklist_credentials, save_org_logo,
)
from .utils import absolute_url, generate_ochecklist_code, generate_race_secret

logger = logging.getLogger(__name__)

MEOS_TABLES = [
    'mopRadio', 'mopClassControl', 'mopTeamMember',
    'mopCompetitor', 'mopTeam', 'mopOrganization',
    'mopClass', 'mopControl', 'mopCompetition',
]


# ─── CompetitionConfig ────────────────────────────────────────────────────────

class CompetitionConfigAdminForm(forms.ModelForm):
    """Formulaire admin de la configuration, enrichi des champs de course.

    ``organizer``, ``homepage``, ``livelox`` et ``logo`` appartiennent à
    ``mopCompetition`` (table MeOS non gérée par Django) : ils sont exposés ici
    pour pouvoir les modifier après la création de la course, sans passer par
    le lien privé de gestion.
    """

    organizer = forms.CharField(
        label=gettext_lazy("Organisateur / club"),
        max_length=64,
        required=False,
    )
    homepage = forms.URLField(
        label=gettext_lazy("Site web de l'organisateur"),
        max_length=128,
        required=False,
        assume_scheme='https',
    )
    livelox = forms.URLField(
        label="Livelox",
        max_length=128,
        required=False,
        assume_scheme='https',
    )
    logo = forms.FileField(
        label=gettext_lazy("Logo de l'organisateur"),
        required=False,
        validators=[validate_org_logo],
        help_text=gettext_lazy("SVG, PNG ou JPEG — 2 Mo maximum."),
    )

    class Meta:
        model = CompetitionConfig
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._competition = None
        cid = getattr(self.instance, 'cid', None)
        if cid is not None:
            self._competition = (
                Mopcompetition.objects.filter(cid=cid, id=1).first()
            )
        if self._competition is not None:
            self.initial.setdefault(
                'organizer', self._competition.organizer or '',
            )
            self.initial.setdefault(
                'homepage', self._competition.homepage or '',
            )
            self.initial.setdefault(
                'livelox', self._competition.livelox or '',
            )
            if self._competition.logo:
                logo_url = reverse(
                    'results:org_logo', args=[self._competition.logo],
                )
                self.fields['logo'].help_text = format_html(
                    '<span class="co-admin-logo-preview">'
                    '<a href="{}" target="_blank" rel="noopener">'
                    '<img src="{}" alt=""></a></span>'
                    '<span class="co-admin-logo-current">{} '
                    '<a href="{}" target="_blank" rel="noopener">{}</a></span>'
                    '<span class="co-admin-logo-hint">{}</span>',
                    logo_url, logo_url,
                    gettext("Logo actuel :"),
                    logo_url, self._competition.logo,
                    self.fields['logo'].help_text,
                )

    def save_competition_fields(self):
        """Reporte organizer/homepage/livelox/logo sur ``mopCompetition`` (cid, id=1)."""
        competition = self._competition
        cleaned = getattr(self, 'cleaned_data', None)
        if competition is None or not cleaned:
            return

        changes = {}

        organizer = cleaned.get('organizer') or ''
        if (competition.organizer or '') != organizer:
            changes['organizer'] = organizer

        homepage = cleaned.get('homepage') or ''
        if (competition.homepage or '') != homepage:
            changes['homepage'] = homepage

        livelox = cleaned.get('livelox') or ''
        if (competition.livelox or '') != livelox:
            changes['livelox'] = livelox

        old_logo = competition.logo or ''
        logo_file = cleaned.get('logo')
        if logo_file:
            new_logo = save_org_logo(logo_file)
            changes['logo'] = new_logo

        if not changes:
            return
        Mopcompetition.objects.filter(cid=self.instance.cid, id=1).update(
            **changes
        )
        if 'logo' in changes and old_logo:
            delete_org_logo(old_logo)


def _competition_name(cid):
    with connection.cursor() as cur:
        cur.execute("SELECT name FROM mopCompetition WHERE cid=%s", [cid])
        row = cur.fetchone()
    return row[0] if row else str(cid)


@admin.register(CompetitionConfig)
class CompetitionConfigAdmin(admin.ModelAdmin):
    form = CompetitionConfigAdminForm
    list_display  = (
        '_name', '_date', 'cid', 'frozen', 'visible', 'deleted', 'score_race',
    )
    list_display_links = ('_name',)
    list_filter   = ('frozen', 'visible', 'deleted', 'score_race')
    list_editable = ('frozen', 'visible', 'deleted')
    search_fields = ('_name',)
    ordering      = ('-cid',)
    readonly_fields = ('created_at',)
    fieldsets = (
        (None, {
            'fields': ('cid', 'frozen', 'visible', 'deleted', 'score_race'),
        }),
        (gettext_lazy("Informations de la course"), {
            'fields': ('organizer', 'homepage', 'livelox', 'logo'),
            'classes': ('co-race-info',),
        }),
        (gettext_lazy("Accès MeOS"), {
            'fields': (
                'api_key', 'manage_token', 'ochecklist_token',
                'ochecklist_code', 'created_at',
            ),
        }),
    )

    def save_model(self, request, obj, form, change):
        # Une course créée directement dans l'admin doit avoir des accès
        # utilisables immédiatement (URL MIP secrète, gestion, O'checklist).
        if not change:
            self._generate_missing_credentials(obj)
        super().save_model(request, obj, form, change)
        if not change and getattr(obj, 'cid', None) is not None:
            mip_services.ensure_race_config(obj.cid)
        # Le formulaire porte organizer/homepage/livelox/logo, absents du
        # modèle CompetitionConfig.
        # Le formulaire inline du changelist (list_editable) est généré par
        # Django : il ne porte pas ces champs et donc pas cette méthode.
        save_race_info = getattr(form, 'save_competition_fields', None)
        if save_race_info is not None:
            save_race_info()

    @staticmethod
    def _generate_missing_credentials(obj):
        """Complète les secrets absents d'une course créée dans l'admin."""
        if not getattr(obj, 'api_key', None):
            obj.api_key = generate_race_secret()
        if not getattr(obj, 'manage_token', None):
            obj.manage_token = generate_race_secret()
        if not getattr(obj, 'ochecklist_token', None):
            obj.ochecklist_token = generate_race_secret()
        if not getattr(obj, 'ochecklist_code', None):
            obj.ochecklist_code = generate_ochecklist_code()

    def get_queryset(self, request):
        existing = {c.cid for c in CompetitionConfig.objects.all()}
        with connection.cursor() as cur:
            cur.execute("SELECT cid FROM mopCompetition")
            all_cids = [row[0] for row in cur.fetchall()]
        for cid in all_cids:
            if cid not in existing:
                CompetitionConfig.objects.create(cid=cid)
        # Ne jamais supprimer une course dotée d'une clé API (course créée
        # depuis le site) : sa configuration porte un secret qui doit survivre
        # à la désynchronisation des tables.
        stale = existing - set(all_cids)
        if stale:
            CompetitionConfig.objects.filter(
                cid__in=stale, api_key__isnull=True,
            ).delete()
        return CompetitionConfig.objects.all()

    def _name(self, obj):
        return _competition_name(obj.cid)
    _name.short_description = gettext_lazy("Compétition")

    def _date(self, obj):
        with connection.cursor() as cur:
            cur.execute("SELECT date FROM mopCompetition WHERE cid=%s", [obj.cid])
            row = cur.fetchone()
        return row[0] if row else '—'
    _date.short_description = gettext_lazy("Date")
    _date.admin_order_field = 'cid'

    actions = [
        'revoke_manage_links',
        'regenerate_api_keys',
        'regenerate_ochecklist_access',
        'delete_mip_config',
    ]

    def revoke_manage_links(self, request, queryset):
        """Révoque les liens de gestion privés (jeton supprimé).

        La clé API MeOS (api_key) reste intacte : les envois MeOS continuent.
        Le lien privé /gestion-course/<jeton>/ devient invalide (404).
        """
        updated = queryset.filter(
            manage_token__isnull=False,
        ).update(manage_token=None)
        self.message_user(
            request,
            gettext(
                "%(n)s lien(s) de gestion révoqué(s) — les clés API MeOS "
                "restent actives."
            )
            % {"n": updated},
            level=messages.WARNING,
        )

    revoke_manage_links.short_description = gettext_lazy(
        "Révoquer les liens de gestion privés"
    )

    def regenerate_api_keys(self, request, queryset):
        """Génère une nouvelle clé API (donc une nouvelle URL MIP)."""
        count = 0
        for config in queryset:
            regenerate_api_key(config)
            count += 1
        self.message_user(
            request,
            gettext(
                "%(n)s clé(s) API régénérée(s) — mettez à jour l'URL MIP "
                "dans MeOS."
            ) % {"n": count},
            level=messages.WARNING,
        )

    regenerate_api_keys.short_description = gettext_lazy(
        "Régénérer les clés API MIP"
    )

    def regenerate_ochecklist_access(self, request, queryset):
        """Génère un nouveau jeton de page et un nouveau code d'envoi."""
        count = 0
        for config in queryset:
            regenerate_ochecklist_credentials(config)
            mip_services.ensure_race_config(config.cid)
            count += 1
        self.message_user(
            request,
            gettext(
                "%(n)s accès O'checklist régénéré(s) — mettez à jour "
                "l'application Android."
            ) % {"n": count},
            level=messages.WARNING,
        )

    regenerate_ochecklist_access.short_description = gettext_lazy(
        "Régénérer les accès O'checklist"
    )

    def delete_mip_config(self, request, queryset):
        """Supprime la configuration MIP et la file d'attente des courses."""
        cids = list(queryset.values_list('cid', flat=True))
        for cid in cids:
            mip_services.delete_race_data(cid)
        self.message_user(
            request,
            gettext(
                "%(n)s configuration(s) MIP supprimée(s) "
                "(relais DNS et file d'attente)."
            ) % {"n": len(cids)},
            level=messages.WARNING,
        )

    delete_mip_config.short_description = gettext_lazy(
        "Supprimer la configuration MIP"
    )

    def has_delete_permission(self, request, obj=None):
        return False

    def _mip_context(self, request, obj):
        """Liens et état MIP/O'checklist affichés sur la fiche admin."""
        cid = obj.cid
        manage_token = getattr(obj, 'manage_token', None)
        ochecklist_token = getattr(obj, 'ochecklist_token', None)
        ochecklist_code = getattr(obj, 'ochecklist_code', None)
        if getattr(obj, 'api_key', None):
            mip_path = reverse(
                'meosmip:updates_key', kwargs={'api_key': obj.api_key},
            )
        else:
            mip_path = reverse('meosmip:updates')
        mip_config = MipRaceConfig.objects.filter(cid=cid).first()
        if mip_config is not None:
            mip_config_admin_url = reverse(
                'admin:meosmip_mipraceconfig_change', args=[cid],
            )
        else:
            # La ligne n'existe pas encore : ouvrir directement le formulaire
            # de création prérempli plutôt qu'une liste vide.
            mip_config_admin_url = (
                reverse('admin:meosmip_mipraceconfig_add')
                + f'?cid={cid}'
            )
        return {
            'show_mip_panel': True,
            'mip_url': absolute_url(request, mip_path),
            'mip_has_key': bool(getattr(obj, 'api_key', None)),
            'mip_config': mip_config,
            'mip_relay_dns': bool(mip_config.relay_dns) if mip_config else False,
            'mip_pending_count': MipUpdate.objects.filter(
                cid=cid, delivered_at__isnull=True,
            ).count(),
            'mip_config_admin_url': mip_config_admin_url,
            'mip_updates_admin_url': (
                reverse('admin:meosmip_mipupdate_changelist')
                + f'?cid__exact={cid}'
            ),
            'manage_url': (
                absolute_url(
                    request,
                    reverse(
                        'results:race_manage',
                        kwargs={'token': manage_token},
                    ),
                ) if manage_token else ''
            ),
            'ochecklist_url': (
                absolute_url(
                    request,
                    reverse(
                        'ochecklist_race_home',
                        kwargs={'token': ochecklist_token},
                    ),
                ) if ochecklist_token else ''
            ),
            'ochecklist_update_url': (
                absolute_url(
                    request,
                    reverse(
                        'ochecklist_update',
                        kwargs={'code': ochecklist_code},
                    ),
                ) if ochecklist_code else ''
            ),
        }

    @method_decorator(csrf_protect)
    def changeform_view(self, request, object_id=None, form_url='', extra_context=None):
        obj = self.get_object(request, object_id) if object_id else None
        if request.method == 'POST' and obj:
            # Les actions maison court-circuitent _changeform_view() : on
            # reproduit ici le contrôle de permission d'édition de l'admin.
            if not self.has_change_permission(request, obj):
                raise PermissionDenied
            if '_regenerate_api_key' in request.POST:
                regenerate_api_key(obj)
                self.message_user(
                    request,
                    gettext(
                        "Clé API régénérée pour cid=%(cid)s — mettez à jour "
                        "l'URL MIP dans MeOS."
                    ) % {"cid": obj.cid},
                    level=messages.WARNING,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
            if '_generate_manage_token' in request.POST:
                ensure_manage_token(obj)
                self.message_user(
                    request,
                    gettext("Lien de gestion généré pour cid=%(cid)s.")
                    % {"cid": obj.cid},
                    level=messages.SUCCESS,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
            if '_regenerate_manage_token' in request.POST:
                regenerate_manage_token(obj)
                self.message_user(
                    request,
                    gettext(
                        "Lien de gestion régénéré pour cid=%(cid)s — "
                        "l'ancien lien ne fonctionne plus."
                    ) % {"cid": obj.cid},
                    level=messages.WARNING,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
            if '_generate_ochecklist' in request.POST:
                ensure_ochecklist_credentials(obj)
                mip_services.ensure_race_config(obj.cid)
                self.message_user(
                    request,
                    gettext("Accès O'checklist générés pour cid=%(cid)s.")
                    % {"cid": obj.cid},
                    level=messages.SUCCESS,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
            if '_regenerate_ochecklist' in request.POST:
                regenerate_ochecklist_credentials(obj)
                mip_services.ensure_race_config(obj.cid)
                self.message_user(
                    request,
                    gettext(
                        "Accès O'checklist régénérés pour cid=%(cid)s — "
                        "mettez à jour l'application Android."
                    ) % {"cid": obj.cid},
                    level=messages.WARNING,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
            if '_toggle_relay_dns' in request.POST:
                enabled = request.POST.get('_toggle_relay_dns') == '1'
                mip_services.set_relay_dns(obj.cid, enabled)
                try:
                    from meosmip.relay import on_relay_dns_toggled
                    on_relay_dns_toggled(obj.cid, enabled)
                except Exception:
                    logger.exception(
                        "admin: relais DNS MIP en échec pour cid=%s", obj.cid,
                    )
                self.message_user(
                    request,
                    gettext("Relais DNS %(state)s pour cid=%(cid)s.")
                    % {
                        "state": (
                            gettext("activé") if enabled
                            else gettext("désactivé")
                        ),
                        "cid": obj.cid,
                    },
                    level=messages.SUCCESS if enabled else messages.WARNING,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
            if '_delete_mip_config' in request.POST:
                mip_services.delete_race_data(obj.cid)
                self.message_user(
                    request,
                    gettext(
                        "Configuration MIP supprimée pour cid=%(cid)s "
                        "(relais DNS et file d'attente)."
                    ) % {"cid": obj.cid},
                    level=messages.WARNING,
                )
                return HttpResponseRedirect(
                    reverse(
                        'admin:results_competitionconfig_change',
                        args=[obj.pk],
                    )
                )
        if request.method == 'POST' and '_delete_mop_data' in request.POST and obj:
            cid = obj.cid
            name = _competition_name(cid)
            with connection.cursor() as cur:
                for table in MEOS_TABLES:
                    cur.execute(f"DELETE FROM `{table}` WHERE cid = %s", [cid])
            mip_services.delete_race_data(cid)
            CompetitionConfig.objects.filter(cid=cid).delete()
            self.message_user(
                request,
                gettext("Compétition supprimée pour cid=%(cid)s (%(name)s).")
                % {"cid": cid, "name": name},
                level=messages.WARNING,
            )
            return HttpResponseRedirect(
                reverse('admin:results_competitionconfig_changelist')
            )
        if request.method == 'POST' and '_delete_logo' in request.POST and obj:
            competition = Mopcompetition.objects.filter(
                cid=obj.cid, id=1,
            ).first()
            logo = (competition.logo or '') if competition else ''
            if logo:
                Mopcompetition.objects.filter(cid=obj.cid, id=1).update(
                    logo='',
                )
                delete_org_logo(logo)
                self.message_user(
                    request,
                    gettext("Logo de l'organisateur supprimé."),
                    level=messages.SUCCESS,
                )
            else:
                self.message_user(
                    request,
                    gettext("Aucun logo à supprimer."),
                    level=messages.WARNING,
                )
            return HttpResponseRedirect(
                reverse(
                    'admin:results_competitionconfig_change',
                    args=[obj.pk],
                )
            )
        if obj:
            competition = Mopcompetition.objects.filter(
                cid=obj.cid, id=1,
            ).first()
            extra_context = extra_context or {}
            extra_context['competition_logo'] = (
                (competition.logo or '') if competition else ''
            )
            extra_context.update(self._mip_context(request, obj))
        return super().changeform_view(request, object_id, form_url, extra_context)


# ─── Modèles Mop* ────────────────────────────────────────────────────────────
# Non enregistrés dans l'admin Django : leurs tables ont une clé primaire
# composite (cid, id) — non supportée par l'admin Django 5.2–6.1. Les données
# MOP restent consultables via les pages publiques de résultats.

admin.site.register(MeosTutorial)
