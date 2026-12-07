from django.urls import path
from . import views
from .classViews import (
    HomeView, CompetitionDetailView, StartListView, StatisticsView,
    EtiquettesView, DriversView, MarkdownDetailView, TutoView,
    CompetitionListView, MeosCheckerView, VerifieMoiView,
)
from .mop_views import mop_update
from .race_views import RaceCreateView, RaceImportIofView, RaceManageView

app_name = 'results'

urlpatterns = [
    # ── Santé ──────────────────────────────────────────────────────────────
    # Sonde de supervision (load balancer, uptime…) — test applicatif + DB.
    # Les deux notations sont servies directement (sans 301 d'APPEND_SLASH),
    # comme pour mop/update : certaines sondes n suivent pas les redirections.
    path('health',  views.health_check),
    path('health/', views.health_check, name='health_check'),

    # ── Accueil ────────────────────────────────────────────────────────────
    path('', HomeView.as_view(), name='home'),

    # ── Création / gestion de course (public, clé API MeOS) ────────────────
    path('creer-course/',            RaceCreateView.as_view(), name='race_create'),
    path('gestion-course/<str:token>/', RaceManageView.as_view(), name='race_manage'),
    path('gestion-course/<str:token>/importer-iof/', RaceImportIofView.as_view(), name='race_import_iof'),

    # ── Logos d'organisateur (fichiers uploadés, org_logo/ à la racine) ────
    path('org_logo/<str:filename>', views.org_logo_file, name='org_logo'),

    # ── Compétition ────────────────────────────────────────────────────────
    path('competition/<int:cid>/', CompetitionDetailView.as_view(), name='competition_detail'),
    path('competition/<int:cid>/start-list/', StartListView.as_view(), name='start_list'),
    path('competition/<int:cid>/stats/', StatisticsView.as_view(), name='statistics'),

    # ── Catégories ─────────────────────────────────────────────────────────
    # class_id : nom de catégorie (ex. 'H21') ou identifiant entier
    path('competition/<int:cid>/class/<str:class_id>/',                     views.class_results,           name='class_results'),
    path('competition/<int:cid>/class/<str:class_id>/live/',                views.live_results,            name='live'),
    path('competition/<int:cid>/class/<str:class_id>/relay/',               views.relay_results,           name='relay_results'),
    path('competition/<int:cid>/class/<str:class_id>/superman/',            views.superman_analysis,       name='superman'),
    path('competition/<int:cid>/class/<str:class_id>/performance/',         views.performance_analysis,    name='performance'),
    path('competition/<int:cid>/class/<str:class_id>/regularity/',          views.regularity_analysis,     name='regularity'),
    path('competition/<int:cid>/class/<str:class_id>/grouping/',            views.grouping_analysis,       name='grouping'),
    path('competition/<int:cid>/class/<str:class_id>/grouping-index/',      views.grouping_index_analysis, name='grouping_index'),
    path('competition/<int:cid>/class/<str:class_id>/duel/',                views.duel_analysis,           name='duel'),
    path('competition/<int:cid>/class/<str:class_id>/recapitulatif/',       views.recapitulatif_analysis,  name='recapitulatif'),
    path('competition/<int:cid>/class/<str:class_id>/recapitulatif/csv/',   views.recapitulatif_csv,       name='recapitulatif_csv'),
    # Analyses course au score (rogaining) — affichées à la place des analyses linéaires
    path('competition/<int:cid>/class/<str:class_id>/score-graph/',         views.score_graph_analysis,    name='score_graph'),
    path('competition/<int:cid>/class/<str:class_id>/score-heatmap/',       views.score_heatmap_analysis,  name='score_heatmap'),
    path('competition/<int:cid>/class/<str:class_id>/score-efficiency/',    views.score_efficiency_analysis, name='score_efficiency'),

    # ── Circuits ───────────────────────────────────────────────────────────
    # course_hash : hash MD5 tronqué 8 chars (ex. 'abc12345')
    # Les MÊMES vues que pour les catégories — _load_class_context détecte
    # automatiquement un hash et charge le circuit correspondant.
    path('competition/<int:cid>/course/<str:class_id>/',                    views.class_results,           name='course_results'),
    path('competition/<int:cid>/course/<str:class_id>/live/',               views.live_results,            name='course_live'),
    path('competition/<int:cid>/course/<str:class_id>/superman/',           views.superman_analysis,       name='course_superman'),
    path('competition/<int:cid>/course/<str:class_id>/performance/',        views.performance_analysis,    name='course_performance'),
    path('competition/<int:cid>/course/<str:class_id>/regularity/',         views.regularity_analysis,     name='course_regularity'),
    path('competition/<int:cid>/course/<str:class_id>/grouping/',           views.grouping_analysis,       name='course_grouping'),
    path('competition/<int:cid>/course/<str:class_id>/grouping-index/',     views.grouping_index_analysis, name='course_grouping_index'),
    path('competition/<int:cid>/course/<str:class_id>/duel/',               views.duel_analysis,           name='course_duel'),
    path('competition/<int:cid>/course/<str:class_id>/recapitulatif/',      views.recapitulatif_analysis,  name='course_recapitulatif'),
    path('competition/<int:cid>/course/<str:class_id>/recapitulatif/csv/',  views.recapitulatif_csv,       name='course_recapitulatif_csv'),
    # Analyses course au score (rogaining) — affichées à la place des analyses linéaires
    path('competition/<int:cid>/course/<str:class_id>/score-graph/',       views.score_graph_analysis,    name='course_score_graph'),
    path('competition/<int:cid>/course/<str:class_id>/score-heatmap/',     views.score_heatmap_analysis,  name='course_score_heatmap'),
    path('competition/<int:cid>/course/<str:class_id>/score-efficiency/',  views.score_efficiency_analysis, name='course_score_efficiency'),

    # ── Concurrent / Organisation ──────────────────────────────────────────
    path('competition/<int:cid>/competitor/<int:competitor_id>/', views.competitor_detail, name='competitor_detail'),
    path('competition/<int:cid>/org/<int:org_id>/',               views.org_results,       name='org_results'),

    # ── API ────────────────────────────────────────────────────────────────
    path('api/<int:cid>/class/<str:class_id>/results/', views.api_class_results, name='api_class_results'),
    path('api/<int:cid>/class/<str:class_id>/live/',     views.api_live_results,  name='api_live_results'),
    path('api/<int:cid>/course/<str:class_id>/live/',    views.api_live_results,  name='api_course_live_results'),
    path('api/<int:cid>/index/',                         views.api_race_index,    name='api_race_index'),

    # ── GEC ───────────────────────────────────────────────────────────────
    path('gec/checker/',    MeosCheckerView.as_view(), name='meos_checker'),
    path('gec/verifie-moi/', VerifieMoiView.as_view(), name='verifie_moi'),

    # ── Tutoriels / Ressources ─────────────────────────────────────────────
    path('tuto/',               TutoView.as_view(), name='tuto'),
    path('tuto/<int:article_id>/', MarkdownDetailView.as_view(), name='markdown'),
    path('etiquettes/',         EtiquettesView.as_view(), name='etiquettes'),
    path('drivers/',            DriversView.as_view(), name='drivers'),
    path('gec/competitions/',   CompetitionListView.as_view(), name='competition_list'),

    # ── MOP ────────────────────────────────────────────────────────────────
    path('mop/update',  mop_update),
    path('mop/update/', mop_update, name='mop_update'),
]
