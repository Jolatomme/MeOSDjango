from django.contrib import admin

from .models import MipRaceConfig, MipUpdate


@admin.register(MipRaceConfig)
class MipRaceConfigAdmin(admin.ModelAdmin):
    list_display = ('cid', 'relay_dns', 'updated_at')
    list_editable = ('relay_dns',)
    search_fields = ('cid',)
    readonly_fields = ('created_at', 'updated_at')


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
