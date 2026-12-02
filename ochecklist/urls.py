from django.urls import path

from . import views

urlpatterns = [
    # L'application Android peut être configurée avec ou sans slash final.
    # APPEND_SLASH=False : sans cette seconde route, /ochecklist/update/<token>
    # renverrait 404 (et non une redirection qui perdrait le corps POST).
    path('update/<str:token>', views.ochecklist_update),
    path('update/<str:token>/', views.ochecklist_update, name='ochecklist_update'),

    # Page et vues d'une course : le jeton porte le cid.
    path('<str:token>/', views.race_home, name='ochecklist_race_home'),
    path('<str:token>/clear/', views.clear_reports, name='ochecklist_clear_reports'),
    path('<str:token>/version/', views.report_version, name='ochecklist_version'),
    path(
        '<str:token>/<int:report_id>/',
        views.report_detail,
        name='ochecklist_report_detail',
    ),
    path(
        '<str:token>/runner/<int:runner_id>/',
        views.runner_detail,
        name='ochecklist_runner_detail',
    ),
]
