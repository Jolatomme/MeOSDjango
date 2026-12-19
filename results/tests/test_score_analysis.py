# -*- coding: utf-8 -*-
"""Tests des analyses course au score (rogaining) — déroulés, heatmap, graphe, efficacité.

Partie 1 : fonctions pures de ``results/score_analysis.py`` (aucun accès DB) —
construction des déroulés par coureur, statistiques par déroulé, métriques
normalisées, cas limites (pointage manquant, abandon, sens inverse, poste
score « 222 (3p) »).

Partie 2 : vues (DB mockée, comme test_views.py) — les analyses linéaires
redirigent vers la heatmap en course au score, les pages score ne sont
accessibles qu'en course au score, la barre d'onglets bascule.
"""

from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import pytest
from django.template.loader import render_to_string
from django.test import RequestFactory

from results.models import STAT_OK, STAT_MP, STAT_DNF
from results.score_analysis import (
    START_NODE, FINISH_NODE,
    build_runner_legs, build_legs_by_runner, build_runner_paths, compute_leg_stats,
    order_leg_columns, compute_heatmap, build_graph_data, compute_efficiency,
    compute_splits_chronological, mark_score_splits,
)


# ── Fixtures de données ─────────────────────────────────────────────────────

def runner(id, rt, name=None, stat=STAT_OK, org=1):
    is_ok = (stat == STAT_OK and rt > 0)
    return SimpleNamespace(
        id=id, rt=rt, stat=stat, org=org,
        name=name or f'Coureur {id}',
        is_ok=is_ok,
        status_label='OK' if is_ok else 'Abandon',
    )


# Deux coureurs, parcours différents (fourche) + un abandon :
#   C1 : Départ → 31 → 32 → Arrivée
#   C2 : Départ → 31 → 33 → Arrivée
#   C3 : abandon avec un seul pointage
RADIO_MAP = {
    1: {31: 1000, 32: 2600},
    2: {31: 1200, 33: 2400},
    3: {31: 900},
}
RUNNERS = [
    runner(1, rt=4000),
    runner(2, rt=3800),
    runner(3, rt=-1, stat=STAT_DNF),
]


# ── Partie 1 : fonctions pures ──────────────────────────────────────────────

class TestBuildRunnerLegs:
    def test_ordre_selon_temps_radio(self):
        legs = build_runner_legs({32: 2600, 31: 1000}, rt=4000)
        assert [(l['from'], l['to']) for l in legs] == [
            (START_NODE, 31), (31, 32), (32, FINISH_NODE),
        ]
        assert [l['time'] for l in legs] == [1000, 1600, 1400]

    def test_temps_invalides_ignores(self):
        legs = build_runner_legs({31: 1000, 32: 0, 33: -5}, rt=2000)
        assert [(l['from'], l['to']) for l in legs] == [
            (START_NODE, 31), (31, FINISH_NODE),
        ]

    def test_sans_arrivee_si_rt_inferieur_dernier_poste(self):
        legs = build_runner_legs({31: 1000, 32: 2600}, rt=2600)
        assert legs[-1]['to'] == 32
        assert FINISH_NODE not in [l['to'] for l in legs]

    def test_non_classe_sans_leg_arrivee(self):
        legs = build_runner_legs({31: 1000}, rt=-1)
        assert [(l['from'], l['to']) for l in legs] == [(START_NODE, 31)]

    def test_sans_aucun_pointage(self):
        assert build_runner_legs({}, rt=4000) == [
            {'from': START_NODE, 'to': FINISH_NODE, 'time': 4000},
        ]
        assert build_runner_legs({}, rt=None) == []


class TestLegStats:
    def test_stats_par_deroule(self):
        legs_by_runner = build_legs_by_runner(RUNNERS, RADIO_MAP)
        stats = compute_leg_stats(legs_by_runner)
        key = (START_NODE, 31)
        assert stats[key]['n'] == 3
        assert stats[key]['best'] == 900
        assert stats[key]['median'] == 1000
        # déroulé propre à une branche : un seul coureur
        assert stats[(31, 32)]['n'] == 1
        assert stats[(31, 33)]['n'] == 1

    def test_colonnes_triees_par_partage_puis_ordre(self):
        legs_by_runner = build_legs_by_runner(RUNNERS, RADIO_MAP)
        stats = compute_leg_stats(legs_by_runner)
        cols = order_leg_columns(stats, legs_by_runner)
        # (start→31) partagé par 3 en premier ; ex æquo dans l'ordre du parcours
        assert cols[0] == (START_NODE, 31)
        assert set(cols[1:]) == {(31, 32), (31, 33), (32, FINISH_NODE),
                                 (33, FINISH_NODE)}


class TestHeatmap:
    def test_cellules_etats(self):
        heat = compute_heatmap(RUNNERS, RADIO_MAP)
        rows = {r['id']: r for r in heat['rows']}
        cols = {c['key']: c for c in heat['columns']}

        # déroulé partagé (3 coureurs) : perte en secondes + rang
        c1 = rows[1]['cells'][(START_NODE, 31)]
        assert c1['state'] == 'ok'
        assert c1['loss'] == 100          # 1000 - 900 (meilleur)
        assert c1['rank'] == 2
        assert c1['pct'] == pytest.approx(100 * 100 / 900)
        assert cols[(START_NODE, 31)]['shared'] is True

        # déroulé propre à une branche (< 3 coureurs) : état 'solo', pas de perte
        solo = rows[1]['cells'][(31, 32)]
        assert solo['state'] == 'solo'
        assert solo['time'] == 1600
        assert solo['loss'] == 0           # best = lui-même
        assert cols[(31, 32)]['shared'] is False

        # déroulé non parcouru par ce coureur
        assert rows[1]['cells'][(31, 33)]['state'] == 'miss'
        # abandon : toutes les cellules 'na'
        assert all(c['state'] == 'na' for c in rows[3]['cells'].values())
        assert rows[3]['is_ok'] is False

    def test_perte_cessee_sur_deroules_partages(self):
        heat = compute_heatmap(RUNNERS, RADIO_MAP)
        rows = {r['id']: r for r in heat['rows']}
        # C1 : perte uniquement sur (start→31) = 100 (les 'solo' ne comptent pas)
        assert rows[1]['total_loss'] == 100


class TestGraph:
    def test_noeuds_et_arcs(self):
        name_map = {31: '31', 32: '222 (3p)', 33: '33 (5p)'}
        legs_by_runner = build_legs_by_runner(RUNNERS, RADIO_MAP)
        graph = build_graph_data(legs_by_runner, name_map)
        node_ids = {n['id'] for n in graph['nodes']}
        assert {START_NODE, FINISH_NODE, 31, 32, 33} <= node_ids
        edge_keys = {(e['from'], e['to']) for e in graph['edges']}
        assert (START_NODE, 31) in edge_keys
        assert (31, 32) in edge_keys and (31, 33) in edge_keys
        # points extraits du libellé MeOS, suffixe « (Np) » retiré du label
        node32 = next(n for n in graph['nodes'] if n['id'] == 32)
        assert node32['points'] == 3
        assert node32['label'] == '222'

    def test_sens_inverse_deux_arcs_distincts(self):
        radios_a = {31: 1000, 32: 2000}
        radios_b = {32: 1000, 31: 2000}
        runners = [runner(1, rt=3000), runner(2, rt=3000)]
        radio_map = {1: radios_a, 2: radios_b}
        legs_by_runner = build_legs_by_runner(runners, radio_map)
        graph = build_graph_data(legs_by_runner, {})
        keys = {(e['from'], e['to']) for e in graph['edges']}
        assert (31, 32) in keys and (32, 31) in keys

    def test_chemin_de_chaque_coureur(self):
        legs_by_runner = build_legs_by_runner(RUNNERS, RADIO_MAP)
        paths = build_runner_paths(legs_by_runner)
        assert paths[1] == [START_NODE, 31, 32, FINISH_NODE]
        assert paths[2] == [START_NODE, 31, 33, FINISH_NODE]
        # abandon après un seul pointage : pas de tronçon vers l'arrivée
        assert paths[3] == [START_NODE, 31]
        # coureur sans aucun tronçon → chemin vide
        assert build_runner_paths({9: []})[9] == []


class TestSplitsChronological:
    """Splits d'une course au score dans l'ordre réel des poinçonnements."""

    CONTROLS_SEQ = [
        {'ctrl_id': 31, 'ctrl_name': '31'},
        {'ctrl_id': 32, 'ctrl_name': '32 (3p)'},
        {'ctrl_id': 33, 'ctrl_name': '33 (5p)'},
    ]

    def test_ordre_chronologique_pas_de_leg_negatif(self):
        # circuit 31→32→33 mais le coureur a pris 33 AVANT 32
        radio_map = {1: {31: 1000, 33: 2000, 32: 3000}}
        splits = compute_splits_chronological(1, self.CONTROLS_SEQ, radio_map)
        assert [sp['ctrl_id'] for sp in splits] == [31, 33, 32]   # ordre réel
        assert [sp['leg_raw'] for sp in splits] == [1000, 1000, 1000]  # jamais négatif
        assert all(sp['neg_leg'] is False for sp in splits)
        assert splits[1]['ctrl_name'] == '33 (5p)'
        assert splits[0]['abs_time'] == '01:40'

    def test_pointages_invalides_ignores(self):
        radio_map = {1: {31: 1000, 32: 0, 33: -5}}
        splits = compute_splits_chronological(1, self.CONTROLS_SEQ, radio_map)
        assert [sp['ctrl_id'] for sp in splits] == [31]

    def test_sans_pointage(self):
        assert compute_splits_chronological(1, self.CONTROLS_SEQ, {}) == []

    def test_mark_score_splits_par_poste(self):
        # deux coureurs, ordres différents : meilleur temps et rangs par poste
        radio_map = {
            1: {31: 1000, 32: 2600},   # tronçon 31→32 : 1600
            2: {31: 900, 32: 2500},    # tronçon 31→32 : 1600 (ex æquo)
            3: {32: 1200, 31: 2400},   # a pris 32 avant 31 ! tronçon 32→31 : 1200
        }
        runners = [runner(1, rt=4000), runner(2, rt=3800), runner(3, rt=3000)]
        for c in runners:
            c.splits = compute_splits_chronological(c.id, self.CONTROLS_SEQ, radio_map)
            c.splits.append({'ctrl_id': FINISH_NODE, 'ctrl_name': 'Arrivée',
                             'leg_raw': c.rt - c.splits[-1]['abs_raw'],
                             'abs_raw': c.rt, 'neg_leg': False,
                             'is_best': False, 'leg_rank': None, 'abs_rank': None})
        mark_score_splits(runners, runners)  # les 3 sont classés
        by = {c.id: {sp['ctrl_id']: sp for sp in c.splits} for c in runners}
        # poste 32 : C3 a poinçonné 32 en premier (départ→32 : 1200, meilleur
        # tronçon vers le 32) ; C1/C2 sont venus de 31 (1600, ex æquo)
        assert by[3][32]['leg_raw'] == 1200
        assert by[3][32]['is_best'] is True and by[3][32]['leg_rank'] == 1
        assert by[1][32]['leg_raw'] == 1600 and by[2][32]['leg_raw'] == 1600
        assert by[1][32]['is_best'] is False
        assert by[1][32]['leg_rank'] == 2 and by[2][32]['leg_rank'] == 2
        # rang absolu au poste 31 : C2 (900) devant C1 (1000) devant C3 (2400)
        assert by[2][31]['abs_rank'] == 1
        assert by[1][31]['abs_rank'] == 2
        assert by[3][31]['abs_rank'] == 3


class TestEfficiency:
    def test_score_points_et_tri(self):
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': '31'},
            {'ctrl_id': 32, 'ctrl_name': '222 (3p)'},
            {'ctrl_id': 33, 'ctrl_name': '33 (5p)'},
        ]
        name_map = {31: '31', 32: '222 (3p)', 33: '33 (5p)'}
        rows = compute_efficiency(RUNNERS, controls_seq, name_map, RADIO_MAP)
        by_id = {r['id']: r for r in rows}
        assert by_id[1]['score'] == 3      # C1 a poinçonné 31 (0p) + 32 (3p)
        assert by_id[2]['score'] == 5      # C2 a poinçonné 31 (0p) + 33 (5p)
        # tri : score décroissant (C2 5 pts devant C1 3 pts malgré un meilleur temps)
        assert [r['id'] for r in rows][:2] == [2, 1]
        # points/min = score * 600 / rt (rt en dixièmes)
        assert by_id[2]['points_per_min'] == pytest.approx(5 * 600 / 3800)
        # abandon : pas de points/min
        assert by_id[3]['points_per_min'] is None


# ── Partie 2 : vues (DB mockée) ─────────────────────────────────────────────

def _competition():
    c = MagicMock(); c.cid = 1; c.name = 'Test'; return c

def _cls():
    c = MagicMock(); c.cid = 1; c.id = 10; c.name = 'H21'; c.ord = 10; return c

def _competitor(id, rt, stat=STAT_OK, name=None):
    c = MagicMock()
    c.id = id; c.rt = rt; c.stat = stat; c.org = 1; c.cls = 10; c.st = 100000
    c.name = name or f'Coureur {id}'
    c.is_ok = (stat == STAT_OK and rt > 0)
    c.status_label = 'OK' if c.is_ok else 'Abandon'
    c.status_badge = 'success'
    return c


def _rf(url='/'):
    return RequestFactory().get(url)


def _patch_common(mock_get404, competitors):
    mock_get404.side_effect = [_competition(), _cls()]
    return competitors


class TestScoreViews:
    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_radio_map', return_value=RADIO_MAP)
    @patch('results.views.get_class_controls',
           return_value=([{'ctrl_id': 31, 'ctrl_name': '31'},
                          {'ctrl_id': 32, 'ctrl_name': '222 (3p)'},
                          {'ctrl_id': 33, 'ctrl_name': '33 (5p)'}],
                         {31: '31', 32: '222 (3p)', 33: '33 (5p)'}))
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views.render')
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_heatmap_rendu_score_race(self, MockComp, mock_get404, mock_render,
                                       *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = RUNNERS
        from results.views import score_heatmap_analysis
        resp = score_heatmap_analysis(_rf(), cid=1, class_id=10)
        assert resp is mock_render.return_value
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/score_heatmap.html'
        assert ctx['score_race'] is True
        assert ctx['no_data'] is False
        assert len(ctx['columns']) == 5
        # colonnes triées : le déroulé partagé en premier
        assert ctx['columns'][0]['key'] == (START_NODE, 31)
        # lignes triées par score décroissant : C2 (5 pts) avant C1 (3 pts)
        assert [r['name'] for r in ctx['rows'][:2]] == ['Coureur 2', 'Coureur 1']

    @patch('results.views.Mopteam')
    @patch('results.views.is_score_race', return_value=False)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_heatmap_indisponible_hors_score(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import score_heatmap_analysis
        resp = score_heatmap_analysis(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert resp['Location'] == '/competition/1/class/10/'

    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_analyses_lineaires_redirigent_en_score(self, MockComp, mock_get404, *_):
        """En course au score, Superman/Duel/… renvoient vers la heatmap score."""
        from results.views import (
            superman_analysis, duel_analysis, performance_analysis,
            regularity_analysis, grouping_analysis, grouping_index_analysis,
            recapitulatif_analysis,
        )
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        for view in (superman_analysis, performance_analysis, regularity_analysis,
                     grouping_analysis, grouping_index_analysis, duel_analysis,
                     recapitulatif_analysis):
            mock_get404.side_effect = [_competition(), _cls()]
            resp = view(_rf(), cid=1, class_id=10)
            assert resp.status_code == 302, view.__name__
            assert 'score-heatmap' in resp['Location'], view.__name__

    @patch('results.views.is_score_race', return_value=False)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_superman_inchange_hors_score(self, MockComp, mock_get404, *_):
        """Hors course au score, Superman ne redirige pas (non-régression)."""
        from results.views import superman_analysis
        _patch_common(mock_get404, None)
        dnf = _competitor(1, rt=-1, stat=STAT_DNF)
        dnf.is_ok = False
        MockComp.objects.filter.return_value = [dnf]
        with patch('results.views.render') as mock_render, \
             patch('results.views.get_org_map', return_value={}), \
             patch('results.views._controls_for', return_value=[]), \
             patch('results.views.get_radio_map', return_value={}):
            superman_analysis(_rf(), cid=1, class_id=10)
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/superman.html'
        assert ctx['no_data'] is True

    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_radio_map', return_value=RADIO_MAP)
    @patch('results.views.get_class_controls',
           return_value=([{'ctrl_id': 31, 'ctrl_name': '31'},
                          {'ctrl_id': 32, 'ctrl_name': '222 (3p)'},
                          {'ctrl_id': 33, 'ctrl_name': '33 (5p)'}],
                         {31: '31', 32: '222 (3p)', 33: '33 (5p)'}))
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views.render')
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_graph_et_efficacite(self, MockComp, mock_get404, mock_render, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = RUNNERS
        from results.views import score_graph_analysis, score_efficiency_analysis

        mock_get404.side_effect = [_competition(), _cls()]
        score_graph_analysis(_rf(), cid=1, class_id=10)
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/score_graph.html'
        assert ctx['no_data'] is False
        assert any(e['from'] == START_NODE for e in ctx['graph_data']['edges'])
        assert 'score-heatmap' in ctx['heatmap_url']
        # données du sélecteur de coureur : chemin + score + temps
        rd = {r['id']: r for r in ctx['runners_data']}
        assert rd[1]['path'] == [START_NODE, 31, 32, FINISH_NODE]
        assert rd[2]['path'] == [START_NODE, 31, 33, FINISH_NODE]
        assert rd[1]['score'] == 3 and rd[2]['score'] == 5
        assert rd[1]['org'] == 'COLE'
        assert rd[1]['rt_fmt']
        # trié par nom
        assert [r['name'] for r in ctx['runners_data']] == sorted(
            (r['name'] for r in ctx['runners_data']), key=str.lower)

        mock_get404.side_effect = [_competition(), _cls()]
        score_efficiency_analysis(_rf(), cid=1, class_id=10)
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/score_efficiency.html'
        assert ctx['rows'][0]['score'] >= ctx['rows'][1]['score']


class TestScoreTemplatesRendering:
    """Rendu réel des trois gabarits score (catch les erreurs de template)."""

    def _base_ctx(self):
        return {
            'competition': SimpleNamespace(cid=1, name='Test'),
            'cls': SimpleNamespace(id='H21', name='H21', cid=1),
            'course': None,
            'current_analysis': 'score_heatmap',
            'score_race': True,
            'partial_analysis': False, 'n_ok': 3, 'n_total': 3,
            'no_data': False,
        }

    def test_heatmap_template(self):
        heat = compute_heatmap(RUNNERS, RADIO_MAP)
        ctx = self._base_ctx()
        ctx.update(
            columns=[{'key': c['key'], 'key_str': f"{c['key'][0]}__{c['key'][1]}",
                      'label': f"{c['key'][0]}→{c['key'][1]}", 'n': c['n'],
                      'shared': c['shared'], 'best_fmt': '1:00',
                      'median_fmt': '1:10'} for c in heat['columns']],
            rows=[{'id': r['id'], 'name': r['name'], 'org': r['org'],
                   'is_ok': r['is_ok'], 'rt': r['rt'], 'rt_fmt': '6:40',
                   'score': 3, 'total_loss': 100, 'total_loss_fmt': '+1:40',
                   'cells': [{'cls': 'hm-0', 'text': '+1:40', 'title': 't'}
                             for _ in heat['columns']]} for r in heat['rows']],
            n_runners=3, n_legs=len(heat['columns']), tri='score',
            highlight_leg='',
        )
        html = render_to_string('results/score_heatmap.html', ctx)
        assert 'score-heatmap' in html
        assert 'hm-cell' in html
        assert 'score-heatmap' in html

    def test_graph_template(self):
        legs_by_runner = build_legs_by_runner(RUNNERS, RADIO_MAP)
        graph = build_graph_data(legs_by_runner, {31: '31', 32: '222 (3p)', 33: '33'})
        for node in graph['nodes']:
            node['label'] = node['label'] or node['id']
        for edge in graph['edges']:
            edge['key'] = f"{edge['from']}__{edge['to']}"
            edge['label'] = 'L'
            edge['best_fmt'] = '1:00'
            edge['median_fmt'] = '1:10'
        runners_data = [
            {'id': r.id, 'name': r.name, 'org': 'COLE', 'score': 3,
             'rt_fmt': '6:40', 'path': build_runner_paths(legs_by_runner)[r.id]}
            for r in RUNNERS
        ]
        ctx = self._base_ctx()
        ctx.update(current_analysis='score_graph', graph_data=graph,
                   runners_data=runners_data,
                   heatmap_url='/competition/1/class/H21/score-heatmap/',
                   n_nodes=len(graph['nodes']), n_edges=len(graph['edges']),
                   n_runners=3)
        html = render_to_string('results/score_graph.html', ctx)
        assert 'scoreGraphData' in html          # bloc json_script
        assert 'scoreGraphRunners' in html       # chemins des coureurs (sélecteur)
        assert 'score-graph.js' in html
        assert 'id="scoreGraphRunner"' in html   # sélecteur de coureur
        assert 'container-fluid' in html         # graphe en pleine largeur
        assert '</script><script>' not in html   # json_script échappe correctement

    def test_efficiency_template(self):
        ctx = self._base_ctx()
        ctx.update(current_analysis='score_efficiency',
                   rows=[{'rank': 1, 'id': 2, 'name': 'Coureur 2', 'org': 'COLE',
                          'is_ok': True, 'rt_fmt': '6:20', 'score': 5, 'ppm': 0.79}],
                   n_runners=1)
        html = render_to_string('results/score_efficiency.html', ctx)
        assert 'Points / min' in html
        assert 'Coureur 2' in html


class TestScoreGraphCss:
    """La couleur des cercles de postes reprend le violet des cartes de CO."""

    def test_cercle_poste_violet_carte(self):
        from pathlib import Path
        css_dir = Path(__file__).resolve().parent.parent / 'static' / 'results' / 'css'
        analysis = (css_dir / 'analysis.css').read_text(encoding='utf-8')
        site = (css_dir / 'site.css').read_text(encoding='utf-8')
        # token violet « carte de CO » défini (clair + sombre)
        assert '--co-map-purple' in site
        assert 'html[data-theme="dark"]' in site
        # les nœuds « control » utilisent ce violet (anneau + libellé)
        assert '.score-graph-node-control .score-graph-node-circle' in analysis
        assert 'var(--co-map-purple)' in analysis


class TestAnalysisTabsScoreRace:
    """La barre d'onglets bascule selon ``score_race``."""

    def _ctx(self, score_race):
        return {
            'competition': SimpleNamespace(cid=1, name='Test'),
            'cls': SimpleNamespace(id='H21', name='H21', cid=1),
            'course': None,
            'current_analysis': 'x',
            'score_race': score_race,
        }

    def test_onglets_score_quand_score_race(self):
        html = render_to_string('results/analysis_tabs.html', self._ctx(True))
        assert 'score-graph' in html
        assert 'score-heatmap' in html
        assert 'score-efficiency' in html
        # analyses linéaires masquées
        assert 'superman' not in html
        assert 'duel' not in html
        assert 'recapitulatif' not in html
        # LIVE et Résultats toujours présents
        assert 'class/H21/live' in html
        assert 'class/H21/' in html

    def test_onglets_lineaires_hors_score_race(self):
        html = render_to_string('results/analysis_tabs.html', self._ctx(False))
        assert 'superman' in html
        assert 'duel' in html
        assert 'score-heatmap' not in html

    def test_onglets_score_mode_circuit(self):
        ctx = self._ctx(True)
        ctx['course'] = {'hash': 'abc12345', 'display_name': 'H21 / H20',
                         'classes': [], 'class_ids': [10]}
        ctx['cls'] = SimpleNamespace(id='abc12345', name='abc12345', cid=1)
        html = render_to_string('results/analysis_tabs.html', ctx)
        assert 'course/abc12345/score-graph' in html
        assert 'course/abc12345/score-heatmap' in html


# ── MOP score : détection par catégorie (usescore) et score remonté ────────

from unittest.mock import MagicMock as _MM
from results.services import is_score_race, entry_score, rank_finishers_score


class TestIsScoreRacePerClass:
    """La course au score est définie par catégorie : attribut MOP usescore."""

    @patch('results.services.Mopclass')
    @patch('results.services.CompetitionConfig')
    def test_usescore_true_detecte(self, MockCfg, MockCls):
        MockCls.objects.filter.return_value.first.return_value = _MM(usescore=True)
        MockCfg.objects.filter.return_value.first.return_value = None
        assert is_score_race(1, 10) is True

    @patch('results.services.Mopclass')
    @patch('results.services.CompetitionConfig')
    def test_usescore_false_pas_score(self, MockCfg, MockCls):
        MockCls.objects.filter.return_value.first.return_value = _MM(usescore=False)
        MockCfg.objects.filter.return_value.first.return_value = _MM(score_race=True)
        # la classe existe et dit non-score : le MOP est autorité pour la catégorie
        assert is_score_race(1, 10) is False

    @patch('results.services.Mopclass')
    @patch('results.services.CompetitionConfig')
    def test_sans_cls_repli_config(self, MockCfg, MockCls):
        MockCfg.objects.filter.return_value.first.return_value = _MM(score_race=True)
        assert is_score_race(1) is True
        assert is_score_race(1, None) is True

    @patch('results.services.Mopclass')
    @patch('results.services.CompetitionConfig')
    def test_cls_inconnue_repli_config(self, MockCfg, MockCls):
        MockCls.objects.filter.return_value.first.return_value = None
        MockCfg.objects.filter.return_value.first.return_value = _MM(score_race=False)
        assert is_score_race(1, 999) is False

    @patch('results.services.Mopclass', side_effect=Exception('db down'))
    @patch('results.services.CompetitionConfig')
    def test_erreur_db_repli_config(self, MockCfg, _MockCls):
        MockCfg.objects.filter.return_value.first.return_value = _MM(score_race=True)
        assert is_score_race(1, 10) is True

    @patch('results.services.CompetitionConfig')
    def test_erreur_filtre_mopclass_repli_config(self, MockCfg):
        """Si la requête mopClass lève vraiment, repli sur CompetitionConfig."""
        with patch('results.services.Mopclass') as MockCls:
            MockCls.objects.filter.side_effect = Exception('db down')
            MockCfg.objects.filter.return_value.first.return_value = _MM(score_race=True)
            assert is_score_race(1, 10) is True
            MockCfg.objects.filter.return_value.first.return_value = _MM(score_race=False)
            assert is_score_race(1, 10) is False


class TestEntryScore:
    """entry_score : score MOP (mopCompetitor.score) prioritaire, sinon calcul
    depuis les libellés de postes « (Np) »."""

    def test_score_mop_prioritaire(self):
        c = SimpleNamespace(id=1, score=68, penalty=0)
        # même avec des postes « (3p) » poinçonnés, le score MOP gagne
        seq = [{'ctrl_id': 32, 'ctrl_name': '222 (3p)'}]
        radio = {1: {32: 1000}}
        assert entry_score(c, seq, {32: '222 (3p)'}, radio) == 68

    def test_repli_calcul_si_score_null(self):
        c = SimpleNamespace(id=1, score=None, penalty=None)
        seq = [{'ctrl_id': 32, 'ctrl_name': '222 (3p)'}, {'ctrl_id': 33, 'ctrl_name': '33 (5p)'}]
        radio = {1: {32: 1000, 33: 2000}}
        assert entry_score(c, seq, {32: '222 (3p)', 33: '33 (5p)'}, radio) == 8

    def test_repli_si_attr_absent(self):
        c = SimpleNamespace(id=1)   # pas d'attribut score du tout
        seq = [{'ctrl_id': 32, 'ctrl_name': '222 (3p)'}]
        radio = {1: {32: 1000}}
        assert entry_score(c, seq, {32: '222 (3p)'}, radio) == 3


class TestRankFinishersScoreMop:
    def test_classement_avec_score_mop(self):
        """Deux coureurs : le score MOP l'emporte sur le calcul par libellés."""
        c1 = SimpleNamespace(id=1, rt=3000, stat=STAT_OK, is_ok=True, score=68, penalty=0)
        c2 = SimpleNamespace(id=2, rt=2000, stat=STAT_OK, is_ok=True, score=60, penalty=0)
        seq = [{'ctrl_id': 31, 'ctrl_name': '31'}]
        finishers, _, _, leader_score = rank_finishers_score(
            [c1, c2], seq, {31: '31'}, {1: {}, 2: {}})
        assert [f.id for f in finishers] == [1, 2]     # 68 pts devant 60 malgré un temps plus long
        assert leader_score == 68
        assert finishers[0].penalty == 0


# ── Vérification générale : live + API en mode score ───────────────────────

import json as _json
from datetime import datetime as _dt
from results.services import rank_live


class TestRankLiveScoreRace:
    def _c(self, id, rt, score):
        return SimpleNamespace(id=id, name=f'C{id}', org=1, stat=STAT_OK,
                               st=378000, rt=rt, is_ok=True, score=score,
                               penalty=0)

    def test_arrives_tries_par_points_puis_temps(self):
        """En course au score, le groupe « arrives » du live est classé par
        points décroissants (score MOP), puis temps — comme le classement."""
        cs = [self._c(1, rt=3000, score=60), self._c(2, rt=2000, score=68),
              self._c(3, rt=1500, score=68)]
        live = rank_live(cs, {}, _dt(2026, 12, 6, 12, 0, 0), [],
                         competition_date=None, score_race=True)
        arrives = [c for c in live if c.live_group == 'arrives']
        # 68 pts d'abord (C2, C3), départage par temps : C3 (rt=1500) devant C2 (rt=2000)
        assert [c.id for c in arrives] == [3, 2, 1]
        assert [c.live_rank for c in arrives] == [1, 2, 3]

    def test_sans_score_race_tri_par_temps(self):
        cs = [self._c(1, rt=3000, score=60), self._c(2, rt=2000, score=68)]
        live = rank_live(cs, {}, _dt(2026, 12, 6, 12, 0, 0), [], score_race=False)
        arrives = [c for c in live if c.live_group == 'arrives']
        assert [c.id for c in arrives] == [2, 1]      # tri par rt (comportement historique)


class TestLiveEtApiScoreRace:
    def _cls(self):
        return SimpleNamespace(id=10, name='H21')

    def test_page_live_passe_score_race_au_template(self):
        """La page LIVE transmet score_race : la barre d'onglets bascule."""
        with patch('results.views._load_class_context',
                   return_value=(MagicMock(cid=1, name='Test'), self._cls(), [], None)), \
             patch('results.views.Mopteam') as MockTeam, \
             patch('results.views._get_adjacent_classes', return_value=(None, None, [])), \
             patch('results.views.get_org_map', return_value={}), \
             patch('results.views.get_radio_map', return_value={}), \
             patch('results.views._controls_for', return_value=[]), \
             patch('results.views.rank_live', return_value=[]), \
             patch('results.views.race_start_clock', return_value=None), \
             patch('results.views.is_score_race', return_value=True), \
             patch('results.views.datetime') as mock_dt, \
             patch('results.views.render') as mock_render:
            from datetime import datetime as dt
            mock_dt.now.return_value = dt(2026, 12, 6, 12, 0, 0)
            MockTeam.objects.filter.return_value.exists.return_value = False
            from results.views import live_results
            live_results(_rf(), cid=1, class_id='H21')
            _, template, ctx = mock_render.call_args[0]
            assert template == 'results/live_results.html'
            assert ctx['score_race'] is True

    def test_api_class_results_mode_score(self):
        """API JSON : en course au score, classement par points + champs score."""
        c1 = SimpleNamespace(id=1, name='A', org=1, cls=10, stat=STAT_OK, st=378000,
                             rt=3000, is_ok=True, score=68, penalty=0)
        c2 = SimpleNamespace(id=2, name='B', org=1, cls=10, stat=STAT_OK, st=378000,
                             rt=2000, is_ok=True, score=60, penalty=2)
        with patch('results.views.is_score_race', return_value=True), \
             patch('results.views.get_org_map', return_value={1: 'COLE'}), \
             patch('results.views.get_class_controls', return_value=([], {})), \
             patch('results.views.get_radio_map', return_value={}), \
             patch('results.views.Mopcompetitor') as MockComp:
            MockComp.objects.filter.return_value = [c1, c2]
            from results.views import api_class_results
            data = _json.loads(api_class_results(_rf(), cid=1, class_id=10).content)
            assert data['score_race'] is True
            assert data['leader_score'] == 68
            assert [r['rank'] for r in data['results']] == [1, 2]
            assert data['results'][0]['score'] == 68      # A premier malgré un temps plus long
            assert data['results'][1]['penalty'] == 2

    def test_api_live_payload_expose_score(self):
        """Le payload live expose score_race et le score/pénalité de chaque coureur."""
        from django.core.cache import cache
        cache.clear()
        r = MagicMock()
        r.id = 1; r.name = 'Alice'; r.org = 1; r.stat = 1
        r.status_label = 'OK'; r.status_badge = 'success'
        r.live_group = 'arrives'; r.live_rank = 1
        r.st = 378000; r.rt = 37990; r.is_ok = True
        r.score = 68; r.penalty = 0
        r.n_punches = 2; r.last_ctrl = 101; r.last_time = 30000
        r.last_punch_clock = 408000; r.progress_pos = 2; r.progress_count = 2
        r.class_obj = None; r.neg_time = False; r.neg_ctrls = []
        r.arrival_ctrl = None; r.arrival_rt = None; r.st_abs = 378000
        with patch('results.views._load_class_context',
                   return_value=(MagicMock(), self._cls(), [r], None)), \
             patch('results.views.Mopteam') as MockTeam, \
             patch('results.views.get_org_map', return_value={1: 'Club'}), \
             patch('results.views.get_radio_map', return_value={}), \
             patch('results.views._controls_for', return_value=[{'ctrl_id': 101, 'ctrl_name': '101'}]), \
             patch('results.views.rank_live', return_value=[r]), \
             patch('results.views.race_start_clock', return_value=378000), \
             patch('results.views.is_score_race', return_value=True), \
             patch('results.views.datetime') as mock_dt:
            from datetime import datetime as dt
            mock_dt.now.return_value = dt(2026, 12, 6, 12, 0, 0)
            MockTeam.objects.filter.return_value.exists.return_value = False
            from results.views import api_live_results
            data = _json.loads(api_live_results(_rf(), cid=1, class_id='H21').content)
            assert data['score_race'] is True
            assert data['runners'][0]['score'] == 68
            assert data['runners'][0]['penalty'] == 0


# ── Partie 3 : branches des vues d'analyse score + helpers ────────────────────

class TestLossCssClass:
    """Paliers de couleur de la heatmap (vert → rouge)."""

    def test_paliers(self):
        from results.views import _loss_css_class
        assert _loss_css_class(-5) == 'hm-best'
        assert _loss_css_class(0) == 'hm-best'
        assert _loss_css_class(100) == 'hm-0'
        assert _loss_css_class(101) == 'hm-1'
        assert _loss_css_class(300) == 'hm-1'
        assert _loss_css_class(301) == 'hm-2'
        assert _loss_css_class(600) == 'hm-2'
        assert _loss_css_class(601) == 'hm-3'


class TestMarkScoreSplitsSansCtrlId:
    def test_cellule_sans_ctrl_id_ignoree(self):
        """Une cellule sans ctrl_id (ou poste non vu par les classés) est
        ignorée sans erreur."""
        c = runner(1, rt=4000)
        c.splits = [{'ctrl_name': '31', 'leg_raw': 1000, 'abs_raw': 1000,
                     'neg_leg': False, 'is_best': False,
                     'leg_rank': None, 'abs_rank': None}]   # pas de ctrl_id
        mark_score_splits([c], [c])
        assert c.splits[0]['is_best'] is False
        assert c.splits[0]['leg_rank'] is None
        assert c.splits[0]['abs_rank'] is None


class TestScoreViewRedirects:
    """Redirections des vues d'analyse score (hors score, relais, CSV)."""

    @patch('results.views._is_relay', return_value=True)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_heatmap_relais_redirect(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import score_heatmap_analysis
        resp = score_heatmap_analysis(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert 'relay' in resp['Location']

    @patch('results.views.is_score_race', return_value=False)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_graph_hors_score_redirect_resultats(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import score_graph_analysis
        resp = score_graph_analysis(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert resp['Location'] == '/competition/1/class/10/'

    @patch('results.views._is_relay', return_value=True)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_graph_relais_redirect(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import score_graph_analysis
        resp = score_graph_analysis(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert 'relay' in resp['Location']

    @patch('results.views.is_score_race', return_value=False)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_efficacite_hors_score_redirect(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import score_efficiency_analysis
        resp = score_efficiency_analysis(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert resp['Location'] == '/competition/1/class/10/'

    @patch('results.views._is_relay', return_value=True)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_efficacite_relais_redirect(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import score_efficiency_analysis
        resp = score_efficiency_analysis(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert 'relay' in resp['Location']

    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_recapitulatif_csv_score_redirect_heatmap(self, MockComp, mock_get404, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = []
        from results.views import recapitulatif_csv
        resp = recapitulatif_csv(_rf(), cid=1, class_id=10)
        assert resp.status_code == 302
        assert 'score-heatmap' in resp['Location']


class TestScoreViewCourseMode:
    """Mode circuit (course) des vues d'analyse score."""

    def _course(self):
        return {
            'hash': 'abc12345', 'class_ids': [10], 'classes': [],
            'display_name': 'H21',
            'control_name_map': {31: '31', 32: '222 (3p)', 33: '33 (5p)'},
            'controls_seq': [{'ctrl_id': 31, 'ctrl_name': '31'},
                             {'ctrl_id': 32, 'ctrl_name': '222 (3p)'},
                             {'ctrl_id': 33, 'ctrl_name': '33 (5p)'}],
        }

    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_radio_map', return_value=RADIO_MAP)
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views._load_class_context')
    @patch('results.views.render')
    def test_graph_mode_circuit(self, mock_render, mock_load, *_):
        course = self._course()
        cls = SimpleNamespace(id='abc12345', name='abc12345', cid=1)
        mock_load.return_value = (_competition(), cls, RUNNERS, course)
        from results.views import score_graph_analysis
        resp = score_graph_analysis(_rf(), cid=1, class_id='abc12345')
        assert resp is mock_render.return_value
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/score_graph.html'
        assert ctx['course'] is course
        # URL de heatmap en mode circuit
        assert 'course/abc12345/score-heatmap' in ctx['heatmap_url']
        # contrôles du circuit pris dans control_name_map + runners_data
        assert ctx['runners_data']
        assert ctx['graph_data']['edges']

    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_radio_map', return_value=RADIO_MAP)
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views._load_class_context')
    @patch('results.views.render')
    def test_efficacite_mode_circuit(self, mock_render, mock_load, *_):
        course = self._course()
        cls = SimpleNamespace(id='abc12345', name='abc12345', cid=1)
        mock_load.return_value = (_competition(), cls, RUNNERS, course)
        from results.views import score_efficiency_analysis
        resp = score_efficiency_analysis(_rf(), cid=1, class_id='abc12345')
        assert resp is mock_render.return_value
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/score_efficiency.html'
        assert ctx['rows'][0]['score'] >= ctx['rows'][1]['score']


class TestScoreHeatmapTriPerte:
    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_radio_map', return_value=RADIO_MAP)
    @patch('results.views.get_class_controls',
           return_value=([{'ctrl_id': 31, 'ctrl_name': '31'},
                          {'ctrl_id': 32, 'ctrl_name': '222 (3p)'},
                          {'ctrl_id': 33, 'ctrl_name': '33 (5p)'}],
                         {31: '31', 32: '222 (3p)', 33: '33 (5p)'}))
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views.render')
    @patch('results.views.get_object_or_404')
    @patch('results.views.Mopcompetitor')
    def test_tri_perte(self, MockComp, mock_get404, mock_render, *_):
        _patch_common(mock_get404, None)
        MockComp.objects.filter.return_value = RUNNERS
        from results.views import score_heatmap_analysis
        resp = score_heatmap_analysis(_rf('/?tri=perte'), cid=1, class_id=10)
        assert resp is mock_render.return_value
        _, _, ctx = mock_render.call_args[0]
        assert ctx['tri'] == 'perte'
        ok_rows = [r for r in ctx['rows'] if r['is_ok']]
        losses = [r['total_loss'] for r in ok_rows]
        assert losses == sorted(losses)   # tri par perte croissante


class TestApiScoreBehind:
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views.get_class_controls', return_value=([], {}))
    @patch('results.views.get_radio_map', return_value={})
    @patch('results.views.Mopcompetitor')
    def test_ecart_en_points(self, MockComp, *_):
        """API : l'écart au leader s'affiche en points en course au score."""
        c1 = SimpleNamespace(id=1, name='A', org=1, cls=10, stat=STAT_OK,
                             st=378000, rt=3000, is_ok=True, score=68, penalty=0)
        c2 = SimpleNamespace(id=2, name='B', org=1, cls=10, stat=STAT_OK,
                             st=378000, rt=2000, is_ok=True, score=60, penalty=2)
        MockComp.objects.filter.return_value = [c1, c2]
        from results.views import api_class_results
        data = _json.loads(api_class_results(_rf(), cid=1, class_id=10).content)
        by_rank = {r['rank']: r for r in data['results']}
        assert by_rank[1]['behind'] == ''        # leader : pas d'écart
        assert by_rank[2]['behind'] == '-8 pts'  # 68 - 60


class TestApiScoreBehindEgalite:
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views.get_class_controls', return_value=([], {}))
    @patch('results.views.get_radio_map', return_value={})
    @patch('results.views.Mopcompetitor')
    def test_egalite_points_ecart_en_temps(self, MockComp, *_):
        """Égalité de points : l'écart au leader s'affiche en temps (+MM:SS)."""
        c1 = SimpleNamespace(id=1, name='A', org=1, cls=10, stat=STAT_OK,
                             st=378000, rt=3000, is_ok=True, score=68, penalty=0)
        c2 = SimpleNamespace(id=2, name='B', org=1, cls=10, stat=STAT_OK,
                             st=378000, rt=4000, is_ok=True, score=68, penalty=0)
        MockComp.objects.filter.return_value = [c1, c2]
        from results.views import api_class_results
        data = _json.loads(api_class_results(_rf(), cid=1, class_id=10).content)
        by_rank = {r['rank']: r for r in data['results']}
        assert by_rank[1]['behind'] == ''
        # même score → pas d'écart de points, mais écart en temps (4000-3000)
        assert by_rank[2]['behind'] == '+01:40'


class TestScoreHeatmapCourseMode:
    @patch('results.views._is_relay', return_value=False)
    @patch('results.views.is_score_race', return_value=True)
    @patch('results.views.get_radio_map', return_value=RADIO_MAP)
    @patch('results.views.get_org_map', return_value={1: 'COLE'})
    @patch('results.views._load_class_context')
    @patch('results.views.render')
    def test_heatmap_mode_circuit(self, mock_render, mock_load, *_):
        course = {
            'hash': 'abc12345', 'class_ids': [10], 'classes': [],
            'display_name': 'H21',
            'control_name_map': {31: '31', 32: '222 (3p)', 33: '33 (5p)'},
            'controls_seq': [{'ctrl_id': 31, 'ctrl_name': '31'},
                             {'ctrl_id': 32, 'ctrl_name': '222 (3p)'},
                             {'ctrl_id': 33, 'ctrl_name': '33 (5p)'}],
        }
        cls = SimpleNamespace(id='abc12345', name='abc12345', cid=1)
        mock_load.return_value = (_competition(), cls, RUNNERS, course)
        from results.views import score_heatmap_analysis
        resp = score_heatmap_analysis(_rf(), cid=1, class_id='abc12345')
        assert resp is mock_render.return_value
        _, template, ctx = mock_render.call_args[0]
        assert template == 'results/score_heatmap.html'
        assert ctx['course'] is course
        assert len(ctx['columns']) == 5   # 5 déroulés (cf. compute_heatmap)
