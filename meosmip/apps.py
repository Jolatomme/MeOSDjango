from django.apps import AppConfig
from django.utils.translation import gettext_lazy


class MeosmipConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'meosmip'
    verbose_name = gettext_lazy("Relais MIP MeOS")
