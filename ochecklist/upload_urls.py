"""Routes courtes d'envoi O'checklist, saisies dans l'application Android."""

from django.urls import path

from . import views

urlpatterns = [
    # APPEND_SLASH=False : sans la seconde route, /o/<code> renverrait 404
    # (et non une redirection qui perdrait le corps POST).
    path('<str:code>', views.ochecklist_update, name='ochecklist_update'),
    path('<str:code>/', views.ochecklist_update),
]
