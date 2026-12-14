import logging

from django.contrib import admin

from .models import MipRaceConfig, MipUpdate

logger = logging.getLogger(__name__)


@admin.register(MipRaceConfig)
class MipRaceConfigAdmin(admin.ModelAdmin):
    list_display = ('cid', 'relay_dns', 'updated_at')
    list_editable = ('relay_dns',)
    search_fields = ('cid',)
    readonly_fields = ('created_at', 'updated_at')

    def save_model(self, request, obj, form, change):
        """Synchronise le relais DNS lorsqu'il est modifié depuis l'admin.

        Le changelist permet de cocher/décocher ``relay_dns`` directement :
        il faut alors annuler les statuts en attente (désactivation) ou
        relayer l'état du dernier rapport (activation), comme le fait la
        page de gestion de course.
        """
        old_relay = False
        if change and obj.pk is not None:
            old_relay = MipRaceConfig.objects.filter(
                pk=obj.pk,
            ).values_list('relay_dns', flat=True).first()
            old_relay = bool(old_relay)
        super().save_model(request, obj, form, change)
        if old_relay == bool(obj.relay_dns):
            return
        try:
            from .relay import on_relay_dns_toggled
            on_relay_dns_toggled(obj.pk, bool(obj.relay_dns))
        except Exception:
            logger.exception(
                "admin MIP: relais DNS en échec pour cid=%s", obj.pk,
            )


@admin.register(MipUpdate)
class MipUpdateAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'cid', 'competitor_id', 'kind', 'card', 'status', 'name',
        'created_at', 'delivered_at',
    )
    list_filter = ('kind', 'cid', 'delivered_at')
    search_fields = ('name', 'card')
    readonly_fields = ('created_at', 'delivered_at')
    date_hierarchy = 'created_at'
