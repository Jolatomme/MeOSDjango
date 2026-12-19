"""
Tests unitaires pour services.py.

Tous les appels DB sont mockés : les tests tournent sans base de données.
"""

from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest

from results.models import STAT_OK, STAT_MP, format_time


# ─── Helpers pour construire des faux objets ──────────────────────────────────

def make_competitor(id, rt, stat=STAT_OK, name="Coureur", org=1, cls=10):
    c = MagicMock()
    c.id   = id
    c.rt   = rt
    c.stat = stat
    c.name = name
    c.org  = org
    c.cls  = cls
    c.is_ok = (stat == STAT_OK and rt > 0)
    return c


def make_radio(id, ctrl, rt):
    r = MagicMock()
    r.id   = id
    r.ctrl = ctrl
    r.rt   = rt
    return r


def make_control(id, name):
    c = MagicMock()
    c.id   = id
    c.name = name
    return c


def make_classcontrol(ctrl, leg=0, ord=1):
    cc = MagicMock()
    cc.ctrl = ctrl
    cc.leg  = leg
    cc.ord  = ord
    return cc


# ─── Tests rank_finishers ──────────────────────────────────────────────────────

class TestRankFinishers:
    """Vérifie le tri, l'attribution du rang et du retard."""

    def _call(self, entries, **kwargs):
        from results.services import rank_finishers
        return rank_finishers(entries, **kwargs)

    def test_classe_par_temps(self):
        c1 = make_competitor(1, rt=6000)   # 10 min
        c2 = make_competitor(2, rt=5000)   # 8 min 20 s → doit être 1er
        finishers, _, _ = self._call([c1, c2])
        assert finishers[0].id == 2
        assert finishers[1].id == 1

    def test_rang_attribue(self):
        c1 = make_competitor(1, rt=5000)
        c2 = make_competitor(2, rt=6000)
        finishers, _, _ = self._call([c1, c2])
        assert finishers[0].rank == 1
        assert finishers[1].rank == 2

    def test_ecart_leader_zero(self):
        c1 = make_competitor(1, rt=5000)
        c2 = make_competitor(2, rt=6000)
        finishers, _, _ = self._call([c1, c2])
        assert finishers[0].time_behind == 0
        assert finishers[1].time_behind == 1000

    def test_non_classes_sans_rang(self):
        c_ok  = make_competitor(1, rt=5000, stat=STAT_OK)
        c_bad = make_competitor(2, rt=-1,   stat=3)      # PM
        c_bad.is_ok = False
        finishers, non_finishers, _ = self._call([c_ok, c_bad])
        assert len(finishers) == 1
        assert len(non_finishers) == 1
        assert non_finishers[0].rank is None
        assert non_finishers[0].time_behind is None

    def test_liste_vide(self):
        finishers, non_finishers, leader = self._call([])
        assert finishers == []
        assert non_finishers == []
        assert leader is None

    def test_ok_predicate_custom(self):
        """Pour les équipes relais, ok_predicate est une lambda."""
        t1 = MagicMock(); t1.stat = STAT_OK; t1.rt = 5000
        t2 = MagicMock(); t2.stat = 4;       t2.rt = -1
        finishers, non_finishers, _ = self._call(
            [t1, t2],
            ok_predicate=lambda t: t.stat == STAT_OK and t.rt > 0,
        )
        assert len(finishers) == 1
        assert len(non_finishers) == 1


# ─── Tests compute_splits ─────────────────────────────────────────────────────

class TestComputeSplits:
    """Vérifie le calcul des temps intermédiaires."""

    def _call(self, runner_id, controls_seq, radio_map, **kwargs):
        from results.services import compute_splits
        return compute_splits(runner_id, controls_seq, radio_map, **kwargs)

    def test_troncon_calcule(self):
        """abs_time=1200 (2 min), prev=0 → leg=1200."""
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        splits = self._call(1, controls_seq, radio_map)
        assert splits[0]['leg_raw'] == 1200
        assert splits[0]['abs_time'] == format_time(1200)

    def test_troncon_suivant(self):
        """P31=1200, P32=2500 → leg P32 = 1300."""
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        radio_map = {1: {31: 1200, 32: 2500}}
        splits = self._call(1, controls_seq, radio_map)
        assert splits[1]['leg_raw'] == 1300

    def test_temps_manquant(self):
        """Si le temps radio est absent, abs_time='-' et leg_raw=None."""
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {}    # coureur sans aucun temps radio
        splits = self._call(1, controls_seq, radio_map)
        assert splits[0]['abs_time'] == '-'
        assert splits[0]['leg_raw'] is None

    def test_troncon_invalide_casse_la_chaine(self):
        """Un temps manquant rend le tronçon suivant inconnu, puis la chaîne
        reprend au poinçon connu d'après."""
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
            {'ctrl_id': 33, 'ctrl_name': 'P33'},
        ]
        radio_map = {1: {32: 2500, 33: 3000}}   # P31 manquant
        splits = self._call(1, controls_seq, radio_map)
        assert splits[0]['leg_raw'] is None
        assert splits[1]['leg_raw'] is None
        assert splits[2]['leg_raw'] == 500      # chaîne reprise

    def test_is_best_init_false(self):
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        splits = self._call(1, controls_seq, radio_map)
        assert splits[0]['is_best'] is False

    def test_coureur_inconnu(self):
        """Un coureur sans entrée dans radio_map renvoie tout à '-'."""
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        splits = self._call(99, controls_seq, {})
        assert splits[0]['abs_time'] == '-'

    def test_troncon_negatif_boitier_desynchronise(self):
        """Poste suivant antérieur au précédent → tronçon négatif signalé."""
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        radio_map = {1: {31: 2000, 32: 1500}}
        splits = self._call(1, controls_seq, radio_map)
        assert splits[1]['leg_raw']   == -500
        assert splits[1]['leg_time']  == "-00:50"
        assert splits[1]['neg_leg']   is True
        assert splits[0]['neg_leg']   is False

    def test_temps_manquant_pas_negatif(self):
        """Un tronçon manquant ne doit pas être signalé comme négatif."""
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        splits = self._call(1, controls_seq, {})
        assert splits[0]['neg_leg'] is False
        assert splits[0]['leg_time'] == '-'

    def test_poincon_avant_depart_affiche_negatif(self):
        """Poinçon antérieur au départ (temps relatif négatif) → affiché en
        négatif, la chaîne des tronçons continue après lui."""
        controls_seq = [
            {'ctrl_id': 53, 'ctrl_name': 'P53'},
            {'ctrl_id': 55, 'ctrl_name': 'P55'},
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
        ]
        radio_map = {1: {53: 210, 55: -350, 31: 310}}
        splits = self._call(1, controls_seq, radio_map)
        assert splits[1]['abs_time'] == '-00:35'
        assert splits[1]['abs_raw']  == -350
        assert splits[1]['leg_raw']  == -560
        assert splits[1]['leg_time'] == '-00:56'
        assert splits[1]['neg_leg']  is True
        assert splits[2]['leg_raw']  == 660
        assert splits[2]['neg_leg']  is False

    def test_poincon_negatif_non_confondu_avec_manquant(self):
        """Un poinçon négatif stocké n'est pas traité comme un manquant."""
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        splits = self._call(1, controls_seq, {1: {31: -350}})
        assert splits[0]['abs_time'] == '-00:35'
        assert splits[0]['leg_raw']  == -350
        assert splits[0]['neg_leg']  is True

    def test_detect_negatives_false_pas_de_marqueur(self):
        """Course au score : un tronçon négatif n'est pas signalé."""
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        radio_map = {1: {31: 2000, 32: 1500}}
        splits = self._call(1, controls_seq, radio_map, detect_negatives=False)
        assert splits[1]['leg_raw'] == -500
        assert splits[1]['neg_leg'] is False
        assert splits[0]['neg_leg'] is False

    def test_detect_negatives_false_ignore_prestart(self):
        """Course au score : les postes présumés avant départ ne sont pas
        marqués « Temps négatif » (l'ordre des postes est libre)."""
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        splits = self._call(1, controls_seq, {1: {31: -350}},
                            prestart_ctrls={31}, detect_negatives=False)
        assert splits[0]['abs_raw'] == -350
        assert splits[0]['leg_raw'] == -350
        assert splits[0]['leg_time'] == '-00:35'
        assert splits[0]['neg_leg'] is False

    def test_poste_manquant_chaine_reprend(self):
        """Poste manquant : tronçons adjacents inconnus, affichage '-',
        et la chaîne reprend au poinçon connu suivant (plus d'affichage
        « avant départ » ni de badge sur simple poste manquant)."""
        controls_seq = [
            {'ctrl_id': 53, 'ctrl_name': 'P53'},
            {'ctrl_id': 55, 'ctrl_name': 'P55'},
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 179, 'ctrl_name': 'P179'},
            {'ctrl_id': 52, 'ctrl_name': 'P52'},
            {'ctrl_id': 54, 'ctrl_name': 'P54'},
        ]
        radio_map = {1: {53: 210, 31: 310, 179: 520, 52: 630, 54: 660}}
        splits = self._call(1, controls_seq, radio_map)
        assert splits[1]['abs_time'] == '-'          # P55 manquant
        assert splits[1]['abs_raw']  is None
        assert splits[1]['leg_raw']  is None
        assert splits[1]['neg_leg']  is False
        assert splits[2]['leg_raw']  is None       # 55→31 : valeur inconnue
        assert splits[3]['leg_raw']  == 210        # 31→179 : chaîne reprise
        assert splits[4]['leg_raw']  == 110
        assert splits[5]['leg_raw']  == 30
        assert splits[3]['neg_leg']  is False

    def test_poste_prestart_cellule_temps_negatif(self):
        """Poste présumé pointé avant le départ : cellule « Temps négatif »,
        tronçon inconnu, et la chaîne reprend au poinçon connu suivant."""
        controls_seq = [
            {'ctrl_id': 53, 'ctrl_name': 'P53'},
            {'ctrl_id': 55, 'ctrl_name': 'P55'},
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 179, 'ctrl_name': 'P179'},
        ]
        radio_map = {1: {53: 210, 31: 310, 179: 520}}
        splits = self._call(1, controls_seq, radio_map, prestart_ctrls={55})
        assert splits[1]['leg_time'] == 'Temps négatif'
        assert splits[1]['leg_raw']  is None
        assert splits[1]['abs_time'] == '-'
        assert splits[1]['neg_leg']  is True
        assert splits[2]['leg_raw']  is None       # 55→31 : valeur inconnue
        assert splits[3]['leg_raw']  == 210        # 31→179 : chaîne reprise
        assert splits[3]['neg_leg']  is False


class TestDetectPrestartCtrls:
    """Postes manquants d'un coureur OK définitif = pointés avant départ."""

    CONTROLS = [
        {'ctrl_id': 101, 'ctrl_name': 'P101'},
        {'ctrl_id': 102, 'ctrl_name': 'P102'},
    ]

    def _c(self, id=1, rt=9000, tstat=STAT_OK, stat=STAT_OK):
        c = make_competitor(id, rt, stat=stat)
        c.tstat = tstat
        return c

    def _detect(self, competitors, radio_map):
        from results.services import attested_ctrls, detect_prestart_ctrls
        attested = attested_ctrls(radio_map)
        return {
            c.id: detect_prestart_ctrls(c, self.CONTROLS, radio_map, attested)
            for c in competitors
        }

    def test_ok_definitif_trou_atteste_detecte(self):
        """Scénario BARROS-VALLET : OK définitif, poste 102 attesté par un
        autre coureur mais absent de ses poinçons → pointé avant départ."""
        c1 = self._c(1)                                   # trou au 102
        c2 = self._c(2)
        result = self._detect(
            [c1, c2], {1: {101: 3000}, 2: {101: 3000, 102: 6000}})
        assert result[1] == {102}
        assert result[2] == set()

    def test_poste_non_atteste_ignore(self):
        """Personne n'a transmis le 102 (boîtier mort / config partielle)
        → pas de diagnostic individuel."""
        c1 = self._c(1)
        c2 = self._c(2)
        result = self._detect([c1, c2], {1: {101: 3000}, 2: {101: 3000}})
        assert result[1] == set()

    def test_non_definitif_pas_de_detection(self):
        """Carte pas encore lue (tstat≠OK) ou statut non-OK : les poinçons
        ne sont pas complets, aucun diagnostic."""
        prel = self._c(1, tstat=0)
        mp   = self._c(2, stat=STAT_MP, rt=-1)
        result = self._detect(
            [prel, mp], {1: {101: 3000}, 2: {101: 3000}})
        assert result[1] == set()
        assert result[2] == set()

    def test_parcours_complet_sans_trou(self):
        c = self._c(1)
        result = self._detect([c], {1: {101: 3000, 102: 6000}})
        assert result[1] == set()


# ─── Tests build_finish_split ─────────────────────────────────────────────────

class TestBuildFinishSplit:
    """Vérifie le tronçon 'Arrivée', y compris les cas négatifs."""

    def _call(self, rt, last_abs=None, **kwargs):
        from results.services import build_finish_split
        return build_finish_split(rt, last_abs, **kwargs)

    def test_troncon_arrivee_normal(self):
        sp = self._call(3000, 2500)
        assert sp['leg_raw']  == 500
        assert sp['leg_time'] == format_time(500)
        assert sp['neg_leg']  is False

    def test_arrivee_avant_dernier_poste(self):
        """rt antérieur au dernier poste → tronçon négatif signalé."""
        sp = self._call(2000, 2500)
        assert sp['leg_raw']  == -500
        assert sp['leg_time'] == "-00:50"
        assert sp['neg_leg']  is True

    def test_detect_negatives_false_pas_de_marqueur(self):
        """Course au score : arrivée antérieure au dernier poste non signalée."""
        sp = self._call(2000, 2500, detect_negatives=False)
        assert sp['leg_raw']  == -500
        assert sp['neg_leg']  is False

    def test_sans_dernier_poste_temps_total(self):
        sp = self._call(3000)
        assert sp['leg_raw']  == 3000
        assert sp['neg_leg']  is False

    def test_sans_dernier_poste_troncon_inconnu(self):
        sp = self._call(3000, None, leg_full_race_if_missing=False)
        assert sp['leg_raw']  is None
        assert sp['leg_time'] == '-'

    def test_non_classe(self):
        sp = self._call(-1)
        assert sp['abs_time'] == '-'
        assert sp['leg_raw']  is None
        assert sp['neg_leg']  is False

    def test_rt_none(self):
        sp = self._call(None)
        assert sp['abs_time'] == '-'


# ─── Tests get_negative_time_stats ────────────────────────────────────────────

class TestGetNegativeTimeStats:
    """get_negative_time_stats distingue le problème individuel du boîtier."""

    def _call(self, cid, competitors, radios, controls, relay_cls_ids=(),
              leg_by_rid=None, leg_controls=None):
        from results.services import get_negative_time_stats
        cls_mock = MagicMock(id=1)
        cls_mock.name = 'H21'
        for c in competitors:
            # Coureurs classés à l'arrivée par défaut (prérequis du
            # calcul) — sauf tstat posé explicitement par le test.
            if not isinstance(getattr(c, 'tstat', None), int):
                c.tstat = STAT_OK

        def fake_gcc(cid_, class_id, leg=None):
            if leg is not None and leg_controls is not None:
                return (leg_controls.get(leg, []), {})
            return (controls, {})

        with patch('results.services.Mopclass.objects') as mock_cls, \
             patch('results.services.Mopcompetitor.objects') as mock_comp, \
             patch('results.services.Mopteam.objects') as mock_team, \
             patch('results.services.Mopteammember.objects') as mock_tm, \
             patch('results.services.get_class_controls',
                   side_effect=fake_gcc), \
             patch('results.services.get_radio_map', return_value=radios):
            mock_cls.filter.return_value = [cls_mock]
            mock_comp.filter.return_value = competitors
            mock_team.filter.return_value.values_list.return_value \
                .distinct.return_value = list(relay_cls_ids)
            mock_tm.filter.return_value = [
                MagicMock(rid=rid, leg=leg)
                for rid, leg in (leg_by_rid or {}).items()
            ]
            return get_negative_time_stats(cid)

    def test_aucun_temps_negatif(self):
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        radios = {1: {31: 1000, 32: 2500}, 2: {31: 1100, 32: 2600}}
        assert self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                             {'ctrl_id': 32, 'ctrl_name': 'P32'}]) is None

    def test_un_seul_coureur_probleme_individuel(self):
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        radios = {1: {31: 2000, 32: 1500}, 2: {31: 1100, 32: 2600}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'}])
        assert stats is not None
        assert stats['count'] == 1
        assert stats['kind']  == 'single'
        assert stats['box_controls'] == {}
        assert 'non effacée' in stats['message']
        assert 'carte SI' in stats['tooltip']
        assert stats['runners'] == [
            {'id': 1, 'name': 'Coureur', 'cls_name': 'H21', 'controls': ['P32']}
        ]

    def test_un_seul_coureur_arrivee_negative(self):
        """Arrivée antérieure au dernier poste → 'Arrivée' listée dans controls."""
        comps = [make_competitor(1, 1000)]
        radios = {1: {31: 1500}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'}])
        assert stats is not None
        assert stats['count'] == 1
        assert stats['kind']  == 'single'
        assert stats['box_controls'] == {}
        assert stats['runners'][0]['controls'] == ['Arrivée']

    def test_troncon_et_arrivee_negatifs_listes(self):
        """Tronçon intermédiaire ET arrivée négatifs → les deux listés."""
        comps = [make_competitor(1, 1000)]
        radios = {1: {31: 2000, 32: 1500}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'}])
        assert stats['runners'][0]['controls'] == ['P32', 'Arrivée']
        assert stats['kind'] == 'single'

    def test_plusieurs_coureurs_meme_poste_boitier(self):
        """Deux coureurs négatifs au MÊME poste → boîtier mal synchronisé."""
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        radios = {1: {31: 2000, 32: 1500}, 2: {31: 2500, 32: 2400}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'}])
        assert stats is not None
        assert stats['count'] == 2
        assert stats['kind']  == 'multiple'
        assert stats['box_controls'] == {'P32': 2}
        assert 'mal synchronisé' in stats['message']
        assert 'boîtier' in stats['tooltip']
        names = [r['name'] for r in stats['runners']]
        assert names == ['Coureur', 'Coureur']

    def test_plusieurs_coureurs_postes_differents_doigt(self):
        """Deux coureurs négatifs à des postes DIFFÉRENTS → doigt non effacé."""
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        radios = {1: {31: 2000, 32: 1500, 33: 3000}, 2: {31: 1000, 32: 2000, 33: 1500}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'},
                                              {'ctrl_id': 33, 'ctrl_name': 'P33'}])
        assert stats is not None
        assert stats['count'] == 2
        assert stats['kind']  == 'single'
        assert stats['box_controls'] == {}
        assert 'postes différents' in stats['message']
        assert 'non effacées' in stats['message']
        controls_par_coureur = [r['controls'] for r in stats['runners']]
        assert ['P32'] in controls_par_coureur
        assert ['P33'] in controls_par_coureur

    def test_boitier_et_doigts_melanges(self):
        """Poste partagé (boîtier) détecté même si d'autres postes sont isolés."""
        comps = [make_competitor(1, 3000), make_competitor(2, 6000)]
        radios = {1: {31: 2000, 32: 1500, 33: 1400}, 2: {31: 2500, 32: 2400, 33: 5600}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'},
                                              {'ctrl_id': 33, 'ctrl_name': 'P33'}])
        assert stats['count'] == 2
        assert stats['kind']  == 'multiple'
        assert stats['box_controls'] == {'P32': 2}
        assert 'au poste P32' in stats['message']
        controls_par_coureur = [r['controls'] for r in stats['runners']]
        assert ['P32', 'P33'] in controls_par_coureur
        assert ['P32'] in controls_par_coureur

    def test_plusieurs_postes_boitier(self):
        """Deux postes partagés → message au pluriel : 'aux postes ...'."""
        comps = [make_competitor(1, 5000), make_competitor(2, 4500),
                 make_competitor(3, 4400), make_competitor(4, 5200)]
        radios = {1: {31: 2000, 32: 1500, 33: 4500},
                  2: {31: 2500, 32: 2400, 33: 4000},
                  3: {31: 4200, 32: 4100, 33: 2000},
                  4: {31: 3000, 32: 5000, 33: 1500}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'},
                                              {'ctrl_id': 33, 'ctrl_name': 'P33'}])
        assert stats['count'] == 4
        assert stats['kind']  == 'multiple'
        assert stats['box_controls'] == {'P32': 3, 'P33': 2}
        assert 'aux postes P32, P33' in stats['message']

    def test_classe_sans_coureur_ignoree(self):
        """Une classe sans coureurs (vide) est ignorée."""
        from results.services import get_negative_time_stats
        comps = [make_competitor(1, 3000)]
        comps[0].tstat = STAT_OK
        radios = {1: {31: 1000, 32: 2500}}
        with patch('results.services.Mopclass.objects') as mock_cls, \
             patch('results.services.Mopcompetitor.objects') as mock_comp, \
             patch('results.services.Mopteam.objects') as mock_team, \
             patch('results.services.get_class_controls',
                   return_value=([{'ctrl_id': 31, 'ctrl_name': 'P31'}], {})), \
             patch('results.services.get_radio_map', return_value=radios):
            cls1 = MagicMock(id=1); cls1.name = 'H21'
            cls2 = MagicMock(id=2); cls2.name = 'D21'
            mock_cls.filter.return_value = [cls1, cls2]
            mock_comp.filter.side_effect = [comps, []]
            mock_team.filter.return_value.values_list.return_value \
                .distinct.return_value = []
            assert get_negative_time_stats(1) is None

    def test_coureur_deja_affecte_ignore(self):
        """Un coureur présent dans 2 classes n'est traité qu'une seule fois."""
        from results.services import get_negative_time_stats
        comps = [make_competitor(1, 3000)]
        comps[0].tstat = STAT_OK
        radios = {1: {31: 2000, 32: 1500}}
        with patch('results.services.Mopclass.objects') as mock_cls, \
             patch('results.services.Mopcompetitor.objects') as mock_comp, \
             patch('results.services.Mopteam.objects') as mock_team, \
             patch('results.services.get_class_controls',
                   return_value=([{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                  {'ctrl_id': 32, 'ctrl_name': 'P32'}], {})), \
             patch('results.services.get_radio_map', return_value=radios):
            cls1 = MagicMock(id=1); cls1.name = 'H21'
            cls2 = MagicMock(id=2); cls2.name = 'D21'
            mock_cls.filter.return_value = [cls1, cls2]
            mock_comp.filter.return_value = comps
            mock_team.filter.return_value.values_list.return_value \
                .distinct.return_value = []
            stats = get_negative_time_stats(1)
        assert stats['count'] == 1
        assert stats['runners'] == [
            {'id': 1, 'name': 'Coureur', 'cls_name': 'H21', 'controls': ['P32']}
        ]

    def test_poste_atteste_manquant_ok_temps_negatif(self):
        """Coureur OK définitif avec un poste radio attesté manquant :
        MeOS étant configuré avec tous les postes en radio, la lecture de
        puce devait tout remonter — un trou signifie « pointé avant le
        départ » (carte SI non effacée) → badge + bandeau."""
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        for c in comps:
            c.tstat = STAT_OK
        radios = {1: {31: 1000, 32: 2500}, 2: {31: 1100}}
        stats = self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                              {'ctrl_id': 32, 'ctrl_name': 'P32'}])
        assert stats is not None
        assert stats['count'] == 1
        assert stats['kind']  == 'single'
        assert stats['runners'][0]['controls'] == ['P32']
        assert 'non effacée' in stats['message']

    def test_poste_manquant_coureur_non_definitif_pas_de_badge(self):
        """Coureur OK non définitif (prel / carte pas encore lue) : les
        poinçons ne sont pas complets, aucun badge sur poste manquant."""
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        for c in comps:
            c.tstat = STAT_OK
        comps[1].tstat = 0          # coureur 2 : carte non lue
        radios = {1: {31: 1000, 32: 2500}, 2: {31: 1100}}
        assert self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                             {'ctrl_id': 32, 'ctrl_name': 'P32'}]) is None

    def test_poste_manquant_pas_atteste_non_presume(self):
        """Poste absent des poinçons de TOUS les coureurs → aucun signal
        (boîtier mort ou poste optionnel)."""
        comps = [make_competitor(1, 3000), make_competitor(2, 4000)]
        for c in comps:
            c.tstat = STAT_OK
        radios = {1: {31: 1000}, 2: {31: 1100}}
        assert self._call(1, comps, radios, [{'ctrl_id': 31, 'ctrl_name': 'P31'},
                                             {'ctrl_id': 32, 'ctrl_name': 'P32'}]) is None

    def test_relais_pas_de_pseudo_positif_fourches(self):
        """Relais : les postes des autres fractions (poinçonnés par
        d'autres) ne flaggent pas un coureur — diagnostic restreint à
        sa fraction et à ses poinçons."""
        c1 = make_competitor(1, rt=3000, cls=1)
        c2 = make_competitor(2, rt=3500, cls=1)
        # Union des fractions (mopClassControl) : 31 leg1 + 32 leg2.
        controls = [{'ctrl_id': 31, 'ctrl_name': 'A'},
                    {'ctrl_id': 32, 'ctrl_name': 'B'}]
        leg_controls = {1: [{'ctrl_id': 31, 'ctrl_name': 'A'}],
                        2: [{'ctrl_id': 32, 'ctrl_name': 'B'}]}
        radios = {1: {31: 1000}, 2: {32: 1500}}
        # Sans le filtre : 32 manquant chez c1 (attesté par c2) → badge
        # « pointé avant le départ » pour les DEUX coureurs.
        stats = self._call(1, [c1, c2], radios, controls,
                           relay_cls_ids=[1],
                           leg_by_rid={1: 1, 2: 2},
                           leg_controls=leg_controls)
        assert stats is None

    def test_relais_troncon_negatif_reel_detecte(self):
        """Relais : un vrai tronçon négatif sur la fraction du coureur
        reste signalé."""
        c1 = make_competitor(1, rt=3000, cls=1)
        controls = [{'ctrl_id': 31, 'ctrl_name': 'A'},
                    {'ctrl_id': 32, 'ctrl_name': 'B'}]
        radios = {1: {31: 2500, 32: 1500}}
        stats = self._call(1, [c1], radios, controls,
                           relay_cls_ids=[1], leg_by_rid={1: 1},
                           leg_controls={1: controls})
        assert stats is not None
        assert stats['count'] == 1
        assert stats['runners'][0]['controls'] == ['B']

    def test_relais_coureur_hors_equipe_ignore(self):
        """Relais : fraction inconnue (membre absent de mopteamMember)
        → coureur non diagnostiqué même si ses poinçons sont négatifs."""
        c1 = make_competitor(1, rt=3000, cls=1)
        controls = [{'ctrl_id': 31, 'ctrl_name': 'A'},
                    {'ctrl_id': 32, 'ctrl_name': 'B'}]
        radios = {1: {31: 2500, 32: 1500}}
        stats = self._call(1, [c1], radios, controls,
                           relay_cls_ids=[1], leg_by_rid={})
        assert stats is None


# ─── Tests mark_best_splits ───────────────────────────────────────────────────

class TestMarkBestSplits:
    """Vérifie que le meilleur tronçon par contrôle est correctement marqué."""

    def _call(self, finishers, all_results):
        from results.services import mark_best_splits
        mark_best_splits(finishers, all_results)

    def _make_with_splits(self, runner_id, leg_raws):
        c = MagicMock()
        c.id     = runner_id
        c.splits = [{'leg_raw': v, 'is_best': False} for v in leg_raws]
        return c

    def test_meilleur_marque(self):
        c1 = self._make_with_splits(1, [1000, 2000])
        c2 = self._make_with_splits(2, [900,  2100])  # P31 meilleur
        self._call([c1, c2], [c1, c2])
        assert c2.splits[0]['is_best'] is True   # 900 < 1000
        assert c1.splits[0]['is_best'] is False
        assert c1.splits[1]['is_best'] is True   # 2000 < 2100
        assert c2.splits[1]['is_best'] is False

    def test_egalite_les_deux_sont_best(self):
        c1 = self._make_with_splits(1, [1000])
        c2 = self._make_with_splits(2, [1000])
        self._call([c1, c2], [c1, c2])
        assert c1.splits[0]['is_best'] is True
        assert c2.splits[0]['is_best'] is True

    def test_temps_manquant_ignore(self):
        c1 = self._make_with_splits(1, [None])
        c2 = self._make_with_splits(2, [1000])
        self._call([c1, c2], [c1, c2])
        assert c1.splits[0]['is_best'] is False
        assert c2.splits[0]['is_best'] is True

    def test_finishers_vides(self):
        """Aucun classé → aucune erreur, aucun is_best."""
        c1 = self._make_with_splits(1, [1000])
        self._call([], [c1])
        assert c1.splits[0]['is_best'] is False


# ─── Tests get_radio_map ──────────────────────────────────────────────────────

class TestGetRadioMap:

    @patch('results.services.Mopradio')
    def test_groupement_par_coureur(self, MockRadio):
        MockRadio.objects.filter.return_value = [
            make_radio(1, 31, 1200),
            make_radio(1, 32, 2500),
            make_radio(2, 31, 1100),
        ]
        from results.services import get_radio_map
        rm = get_radio_map(cid=1, runner_ids=[1, 2])

        assert rm[1][31] == 1200
        assert rm[1][32] == 2500
        assert rm[2][31] == 1100

    @patch('results.services.Mopradio')
    def test_coureur_sans_temps_absent(self, MockRadio):
        MockRadio.objects.filter.return_value = []
        from results.services import get_radio_map
        rm = get_radio_map(cid=1, runner_ids=[99])
        assert rm == {}


# ─── Tests get_org_map ────────────────────────────────────────────────────────

class TestGetOrgMap:

    @patch('results.services.Moporganization')
    def test_retourne_noms(self, MockOrg):
        org = MagicMock(); org.id = 5; org.name = 'COLE'
        MockOrg.objects.filter.return_value = [org]
        from results.services import get_org_map
        m = get_org_map(cid=1)
        assert m[5] == 'COLE'

    @patch('results.services.Moporganization')
    def test_as_objects(self, MockOrg):
        org = MagicMock(); org.id = 5; org.name = 'COLE'
        MockOrg.objects.filter.return_value = [org]
        from results.services import get_org_map
        m = get_org_map(cid=1, as_objects=True)
        assert m[5] is org


# ─── Tests build_rank_map ──────────────────────────────────────────────────────

class TestBuildRankMap:
    """Vérifie le classement olympique (ex-æquo = même rang)."""

    def _call(self, entries):
        from results.services import build_rank_map
        return build_rank_map(entries)

    def test_liste_vide(self):
        assert self._call([]) == {}

    def test_un_element(self):
        assert self._call([(1000, 1)]) == {1: 1}

    def test_deux_elements_ordre_croissant(self):
        result = self._call([(1000, 1), (1500, 2)])
        assert result == {1: 1, 2: 2}

    def test_exaequo_meme_rang(self):
        """Deux coureurs avec le même temps → même rang."""
        result = self._call([(1000, 1), (1000, 2)])
        assert result[1] == 1
        assert result[2] == 1

    def test_exaequo_puis_suivant_rang_olympique(self):
        """1,1,2 → rangs olympiques 1, 1, 3 (pas 1, 1, 2)."""
        result = self._call([(1000, 'a'), (1000, 'b'), (1500, 'c')])
        assert result['a'] == 1
        assert result['b'] == 1
        assert result['c'] == 3

    def test_ids_variés(self):
        """Les identifiants peuvent être des entiers ou des chaînes."""
        result = self._call([(800, 'x'), (900, 'y'), (1000, 'z')])
        assert result['x'] == 1
        assert result['y'] == 2
        assert result['z'] == 3


# ─── Tests compute_splits — nouveaux champs (abs_raw, leg_rank, abs_rank) ─────

class TestComputeSplitsNewFields:
    """Vérifie les champs ajoutés dans compute_splits : abs_raw, leg_rank, abs_rank."""

    def _call(self, runner_id, controls_seq, radio_map):
        from results.services import compute_splits
        return compute_splits(runner_id, controls_seq, radio_map)

    def test_abs_raw_egal_temps_cumule(self):
        """abs_raw doit contenir le temps radio brut (cumulé, pas tronçon)."""
        splits = self._call(1, [{'ctrl_id': 31, 'ctrl_name': 'P31'}], {1: {31: 1200}})
        assert splits[0]['abs_raw'] == 1200

    def test_abs_raw_none_si_poste_manquant(self):
        """abs_raw vaut None quand le poste n'est pas dans le radio_map."""
        splits = self._call(1, [{'ctrl_id': 31, 'ctrl_name': 'P31'}], {})
        assert splits[0]['abs_raw'] is None

    def test_abs_raw_deux_controles_independants(self):
        """abs_raw est le temps cumulé de chaque poste, indépendamment."""
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        splits = self._call(1, controls_seq, {1: {31: 1200, 32: 2500}})
        assert splits[0]['abs_raw'] == 1200
        assert splits[1]['abs_raw'] == 2500   # cumulé, pas 1300

    def test_abs_raw_poste_sans_cascade(self):
        """Même si P31 manque, abs_raw de P32 reste valide (calc. absolu indépendant)."""
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        splits = self._call(1, controls_seq, {1: {32: 2500}})
        assert splits[0]['abs_raw'] is None   # P31 absent
        assert splits[1]['abs_raw'] == 2500   # P32 connu → abs_raw valide

    def test_leg_rank_initialise_none(self):
        """leg_rank doit être None à la sortie de compute_splits (avant rank_splits)."""
        splits = self._call(1, [{'ctrl_id': 31, 'ctrl_name': 'P31'}], {1: {31: 1200}})
        assert splits[0]['leg_rank'] is None

    def test_abs_rank_initialise_none(self):
        """abs_rank doit être None à la sortie de compute_splits (avant rank_splits)."""
        splits = self._call(1, [{'ctrl_id': 31, 'ctrl_name': 'P31'}], {1: {31: 1200}})
        assert splits[0]['abs_rank'] is None

    def test_tous_les_champs_presents(self):
        """Tous les champs attendus sont présents dans chaque split."""
        splits = self._call(1, [{'ctrl_id': 31, 'ctrl_name': 'P31'}], {1: {31: 1200}})
        expected = {'ctrl_name', 'abs_time', 'leg_time', 'leg_raw', 'abs_raw',
                    'is_best', 'leg_rank', 'abs_rank'}
        assert expected.issubset(splits[0].keys())


# ─── Tests rank_splits ────────────────────────────────────────────────────────

class TestRankSplits:
    """Vérifie le calcul des classements par tronçon (leg_rank) et au cumulé (abs_rank)."""

    def _make(self, runner_id, leg_raws, abs_raws):
        """Construit un faux coureur avec splits pré-remplis."""
        c = MagicMock()
        c.id     = runner_id
        c.splits = [
            {'leg_raw': lg, 'abs_raw': ab, 'leg_rank': None, 'abs_rank': None}
            for lg, ab in zip(leg_raws, abs_raws)
        ]
        return c

    def _call(self, finishers, all_results=None):
        from results.services import rank_splits
        rank_splits(finishers, all_results if all_results is not None else finishers)

    # ── Cas de base ──────────────────────────────────────────────────────────

    def test_un_seul_coureur_leg_rank_1(self):
        c = self._make(1, [1000], [1000])
        self._call([c])
        assert c.splits[0]['leg_rank'] == 1

    def test_un_seul_coureur_abs_rank_1(self):
        c = self._make(1, [1000], [1000])
        self._call([c])
        assert c.splits[0]['abs_rank'] == 1

    def test_leg_rank_ordre_croissant(self):
        """Le coureur avec le plus petit leg_raw est leg_rank=1."""
        c1 = self._make(1, [1200], [1200])
        c2 = self._make(2, [1000], [1000])
        self._call([c1, c2])
        assert c2.splits[0]['leg_rank'] == 1
        assert c1.splits[0]['leg_rank'] == 2

    def test_abs_rank_ordre_croissant(self):
        """Le coureur avec le plus petit abs_raw est abs_rank=1."""
        c1 = self._make(1, [1000], [2000])
        c2 = self._make(2, [1000], [1500])
        self._call([c1, c2])
        assert c2.splits[0]['abs_rank'] == 1
        assert c1.splits[0]['abs_rank'] == 2

    # ── Divergence leg_rank vs abs_rank ──────────────────────────────────────

    def test_leg_rank_et_abs_rank_peuvent_diverger(self):
        """Un coureur peut être 1er sur le tronçon mais 2e au cumulé (parti plus tard).

        c1 : abs_raw=950  (parti très tôt), leg_raw=1200
        c2 : abs_raw=1100 (parti plus tard), leg_raw=900
        → leg: c2=1, c1=2   /   abs: c1=1, c2=2
        """
        c1 = self._make(1, [1200], [950])
        c2 = self._make(2, [900],  [1100])
        self._call([c1, c2])
        assert c2.splits[0]['leg_rank'] == 1
        assert c1.splits[0]['leg_rank'] == 2
        assert c1.splits[0]['abs_rank'] == 1
        assert c2.splits[0]['abs_rank'] == 2

    # ── Non-classés ──────────────────────────────────────────────────────────

    def test_dnf_hors_finishers_recoit_none(self):
        """Un coureur non dans finishers ne reçoit ni leg_rank ni abs_rank."""
        c_ok  = self._make(1, [1000], [1000])
        c_dnf = self._make(2, [1100], [1100])
        self._call([c_ok], all_results=[c_ok, c_dnf])
        assert c_ok.splits[0]['leg_rank']  == 1
        assert c_dnf.splits[0]['leg_rank'] is None
        assert c_dnf.splits[0]['abs_rank'] is None

    # ── Temps manquants ───────────────────────────────────────────────────────

    def test_leg_raw_none_exclu_du_classement_troncon(self):
        """Un coureur avec leg_raw=None n'entre pas dans le classement tronçon."""
        c1 = self._make(1, [None], [None])
        c2 = self._make(2, [1000], [1000])
        self._call([c1, c2])
        assert c1.splits[0]['leg_rank'] is None
        assert c2.splits[0]['leg_rank'] == 1

    def test_abs_raw_none_exclu_du_classement_cumule(self):
        """Un coureur avec abs_raw=None n'entre pas dans le classement cumulé."""
        c1 = self._make(1, [None], [None])
        c2 = self._make(2, [1000], [1000])
        self._call([c1, c2])
        assert c1.splits[0]['abs_rank'] is None
        assert c2.splits[0]['abs_rank'] == 1

    # ── Égalités ─────────────────────────────────────────────────────────────

    def test_egalite_leg_rank_meme_rang(self):
        """Deux coureurs avec le même leg_raw reçoivent le même rang (olympic ranking)."""
        c1 = self._make(1, [1000], [1000])
        c2 = self._make(2, [1000], [1500])
        self._call([c1, c2])
        assert c1.splits[0]['leg_rank'] == 1
        assert c2.splits[0]['leg_rank'] == 1   # ex-æquo → même rang

    # ── Plusieurs postes ──────────────────────────────────────────────────────

    def test_plusieurs_controles_calcules_independamment(self):
        """P31 : c1 gagne; P32 : c2 gagne. Les rangs sont bien séparés."""
        c1 = self._make(1, [900,  1500], [900,  2400])
        c2 = self._make(2, [1100, 1200], [1100, 2300])
        self._call([c1, c2])
        assert c1.splits[0]['leg_rank'] == 1   # P31 : c1 gagne
        assert c2.splits[0]['leg_rank'] == 2
        assert c2.splits[1]['leg_rank'] == 1   # P32 : c2 gagne
        assert c1.splits[1]['leg_rank'] == 2
        # Cumulé P32 : c1 abs=2400 > c2 abs=2300
        assert c2.splits[1]['abs_rank'] == 1
        assert c1.splits[1]['abs_rank'] == 2

    # ── Robustesse ────────────────────────────────────────────────────────────

    def test_finishers_vides_ne_plante_pas(self):
        """Aucun finisseur → pas d'exception, tous les rangs restent None."""
        c = self._make(1, [1000], [1000])
        self._call([], all_results=[c])
        assert c.splits[0]['leg_rank'] is None
        assert c.splits[0]['abs_rank'] is None

    def test_un_finisseur_avec_non_classe(self):
        """1 finisseur + 1 DNF : finisseur=1, DNF=None."""
        c_ok  = self._make(1, [1000], [1000])
        c_dnf = self._make(2, [900],  [900])
        self._call([c_ok], all_results=[c_ok, c_dnf])
        assert c_ok.splits[0]['leg_rank']  == 1
        assert c_dnf.splits[0]['leg_rank'] is None

    def test_coureur_moins_avance_est_ignore(self):
        """Guard « idx >= len(c.splits) » : un concurrent qui n'a pas encore
        tous les tronçons du leader est ignoré sur les index manquants —
        même situation que mark_best_splits (poste manquant côté MeOS)."""
        c1 = self._make(1, [1000, 900], [1000, 1900])
        c2 = self._make(2, [1000],      [1000])
        self._call([c1], all_results=[c1, c2])
        assert c1.splits[1]['leg_rank'] == 1
        # c2 n'a qu'un tronçon : aucun index 1 n'est touché, pas d'IndexError
        assert len(c2.splits) == 1
        assert c2.splits[0]['leg_rank'] is None   # non classé (hors finishers)


# ─── Tests has_completed ──────────────────────────────────────────────────────

class TestHasCompleted:
    """Porte par catégorie : True si au moins un concurrent/équipe a terminé."""

    @staticmethod
    def _call(entries):
        from results.services import has_completed
        return has_completed(entries)

    def test_liste_vide(self):
        assert self._call([]) is False

    def test_arrive_is_ok(self):
        e = SimpleNamespace(is_ok=True, rt=5000, prel=False, stat=STAT_OK)
        assert self._call([e]) is True

    def test_preliberee_arrivee_compte(self):
        """prel (arrivée radio détectée, puce non lue) + rt>0 → terminée."""
        e = SimpleNamespace(is_ok=False, rt=5000, prel=True, stat=STAT_MP)
        assert self._call([e]) is True

    def test_en_course_ne_compte_pas(self):
        e = SimpleNamespace(is_ok=False, rt=0, prel=False, stat=STAT_MP)
        assert self._call([e]) is False

    # ── Robustesse rt ────────────────────────────────────────────────────────

    def test_rt_non_convertible_retombe_zero(self):
        """rt non numérique dont int() lève (mock exotique) → rt_val = 0 :
        le coureur ne compte pas comme terminé et la vue ne plante pas."""
        e = SimpleNamespace(is_ok=False, rt='abc', prel=True, stat=STAT_MP)
        assert self._call([e]) is False

    def test_rt_float_nan_retombe_zero(self):
        """float('nan') est bien un int/float, mais int(nan) lève → rt_val = 0."""
        e = SimpleNamespace(is_ok=False, rt=float('nan'), prel=True, stat=STAT_MP)
        assert self._call([e]) is False

    def test_rt_numerique_en_chaine(self):
        """rt convertible ('5000') → prel + rt>0 compte quand même."""
        e = SimpleNamespace(is_ok=False, rt='5000', prel=True, stat=STAT_MP)
        assert self._call([e]) is True

    # ── Équipes relais (pas d'is_ok) ─────────────────────────────────────────

    def test_equipe_stat_ok_rt_positif_compte(self):
        """MopTeam n'a pas d'is_ok : le fallback stat==OK et rt>0 fait foi."""
        team = SimpleNamespace(stat=STAT_OK, rt=5000)
        assert self._call([team]) is True

    def test_equipe_stat_ok_rt_negatif_ne_compte_pas(self):
        """stat OK mais rt<=0 (pas de temps) → pas encore terminée."""
        team = SimpleNamespace(stat=STAT_OK, rt=-1)
        assert self._call([team]) is False

    def test_arret_au_premier_termine(self):
        """Le premier terminé suffit : la liste n'est pas entièrement scannée."""
        termine = SimpleNamespace(is_ok=True, rt=5000)
        suivant = SimpleNamespace(is_ok=False, rt='inexploitable', prel=False,
                                  stat=STAT_MP)
        assert self._call([termine, suivant]) is True


# ─── Tests _now_abs ───────────────────────────────────────────────────────────

class TestNowAbs:
    """Horloge absolue : 1/10 s depuis 00:00 du jour de la compétition.

    L'offset jour permet de distinguer « En course » d'« En attente » quand
    la compétition est dans le futur ou passe minuit.
    """

    class _SansDate:
        """Objet lisible par clock_tenths (hour/minute/second) mais sans
        méthode date() — reproduit un datetime exotique/mocké."""
        hour, minute, second = 12, 0, 0

    @staticmethod
    def _call(comp_date, now):
        from results.services import _now_abs
        return _now_abs(comp_date, now)

    def test_sans_date(self):
        """Pas de date de compétition → simple horloge modulo jour."""
        assert self._call(None, datetime(2025, 8, 14, 12, 0, 0)) == 432000

    def test_date_non_date_retombe_horloge(self):
        """date non exploitable (type inattendu) → idem, pas d'offset."""
        assert self._call('14/08/2025', datetime(2025, 8, 14, 12, 0, 0)) == 432000

    def test_meme_jour(self):
        """Compétition le jour même → offset nul."""
        assert self._call(date(2025, 8, 14), datetime(2025, 8, 14, 12, 0, 0)) == 432000

    def test_jour_suivant(self):
        """Course passée minuit : +1 jour (864 000) + l'heure locale."""
        assert self._call(date(2025, 8, 13),
                          datetime(2025, 8, 14, 12, 0, 0)) == 864000 + 432000

    def test_plusieurs_jours(self):
        """Épreuve de plusieurs jours (trail) : offset multiplié."""
        assert self._call(date(2025, 8, 11),
                          datetime(2025, 8, 14, 1, 0, 0)) == 3 * 864000 + 36000

    def test_date_future(self):
        """Compétition dans le futur → valeur négative (« En attente »)."""
        assert self._call(date(2025, 8, 16),
                          datetime(2025, 8, 14, 12, 0, 0)) == -2 * 864000 + 432000

    def test_now_sans_date_retombe_horloge(self):
        """now.date() qui lève → on retombe sur l'horloge, pas d'exception."""
        assert self._call(date(2025, 8, 13), self._SansDate()) == 432000


# ─── Tests format_control_label ───────────────────────────────────────────────

class TestFormatControlLabel:
    """Libellés de postes : points « (Np) » retirés, suffixe « -N » conservé."""

    def _call(self, name, ordinal=None):
        from results.services import format_control_label
        return format_control_label(name, ordinal)

    def test_suffixe_points_retire(self):
        assert self._call('222 (3p)') == '222'

    def test_points_decimaux(self):
        assert self._call('222 (3.5p)') == '222'
        assert self._call('222 (3,5p)') == '222'

    def test_suffixe_tiret_conserve(self):
        assert self._call('222 (3p)-1') == '222-1'
        assert self._call('222-2') == '222-2'

    def test_numero_ordinal_prefixe(self):
        assert self._call('222 (3p)', 1) == '1-222'
        assert self._call('222 (3p)-1', 2) == '2-222-1'

    def test_sans_suffixe_inchange(self):
        assert self._call('222') == '222'
        assert self._call(31, 2) == '2-31'


# ─── Tests course au score ────────────────────────────────────────────────────

class TestExtractControlPoints:
    """Points lus dans les noms de postes MeOS « (Np) »."""

    def _call(self, name):
        from results.services import extract_control_points
        return extract_control_points(name)

    def test_points_entiers(self):
        assert self._call('222 (3p)') == 3

    def test_points_decimaux(self):
        assert self._call('31 (10.5p)') == 10.5
        assert self._call('31 (10,5p)') == 10.5

    def test_sans_points(self):
        assert self._call('45') == 0
        assert self._call(None) == 0

    def test_points_float_invalide(self):
        with patch('results.services.float', side_effect=ValueError,
                   create=True):
            assert self._call('31 (3p)') == 0


class TestComputeRunnerScore:
    """Somme des points des postes réellement poinçonnés."""

    CONTROLS = [{'ctrl_id': 31}, {'ctrl_id': 32}]
    NAMES = {31: '31 (10p)', 32: '32 (5p)'}

    def _call(self, runner_id, radio_map):
        from results.services import compute_runner_score
        return compute_runner_score(
            runner_id, self.CONTROLS, self.NAMES, radio_map,
        )

    def test_somme_des_postes_poinconnes(self):
        assert self._call(1, {1: {31: 100, 32: 200}}) == 15

    def test_ignore_poste_non_poinconne(self):
        assert self._call(1, {1: {31: 100}}) == 10

    def test_ignore_temps_negatif(self):
        assert self._call(1, {1: {31: 100, 32: -5}}) == 10

    def test_coureur_sans_poincon(self):
        assert self._call(99, {1: {31: 100}}) == 0


class TestRankFinishersScore:
    """Classement par points décroissants puis temps croissants."""

    CONTROLS = [{'ctrl_id': 31}, {'ctrl_id': 32}]
    NAMES = {31: '31 (10p)', 32: '32 (5p)'}

    def _call(self, entries, radio_map):
        from results.services import rank_finishers_score
        return rank_finishers_score(
            entries, self.CONTROLS, self.NAMES, radio_map,
        )

    def test_points_puis_temps(self):
        c1 = make_competitor(1, rt=5000)     # 15 pts
        c2 = make_competitor(2, rt=4000)     # 10 pts
        c3 = make_competitor(3, rt=3000)     # 10 pts, plus rapide
        radio_map = {
            1: {31: 100, 32: 200},
            2: {31: 100},
            3: {31: 100},
        }
        finishers, _, leader_time, leader_score = self._call(
            [c1, c2, c3], radio_map,
        )
        assert [c.id for c in finishers] == [1, 3, 2]
        assert [c.rank for c in finishers] == [1, 2, 3]
        assert [c.score for c in finishers] == [15, 10, 10]
        assert leader_time == 5000
        assert leader_score == 15

    def test_non_classe_score_zero(self):
        ok = make_competitor(1, rt=5000)
        pm = make_competitor(2, rt=-1, stat=STAT_MP)
        pm.is_ok = False
        _, non_finishers, _, _ = self._call(
            [ok, pm], {1: {31: 100}},
        )
        assert non_finishers[0].rank is None
        assert non_finishers[0].score == 0


class TestIsScoreRace:
    """Drapeau porté par CompetitionConfig, faux si absent ou en erreur."""

    @patch('results.services.CompetitionConfig')
    def test_true(self, MockConfig):
        MockConfig.objects.filter.return_value.first.return_value = (
            SimpleNamespace(score_race=True)
        )
        from results.services import is_score_race
        assert is_score_race(12) is True

    @patch('results.services.CompetitionConfig')
    def test_false(self, MockConfig):
        MockConfig.objects.filter.return_value.first.return_value = (
            SimpleNamespace(score_race=False)
        )
        from results.services import is_score_race
        assert is_score_race(12) is False

    @patch('results.services.CompetitionConfig')
    def test_absente(self, MockConfig):
        MockConfig.objects.filter.return_value.first.return_value = None
        from results.services import is_score_race
        assert is_score_race(12) is False

    @patch('results.services.CompetitionConfig')
    def test_erreur_db(self, MockConfig):
        MockConfig.objects.filter.side_effect = Exception('db down')
        from results.services import is_score_race
        assert is_score_race(12) is False


# ─── Tests get_class_controls ─────────────────────────────────────────────────

class TestGetClassControls:
    """Vérifie le chargement et l'ordonnancement des contrôles d'une catégorie."""

    def _make_cc(self, ctrl, leg=1, ord_=1):
        cc = MagicMock()
        cc.ctrl = ctrl
        cc.leg  = leg
        cc.ord  = ord_
        return cc

    def _make_ctrl(self, id_, name):
        c = MagicMock()
        c.id   = id_
        c.name = name
        return c

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_retourne_sequence_et_map(self, MockCC, MockCtrl):
        MockCC.objects.filter.return_value.order_by.return_value = [
            self._make_cc(31, leg=1, ord_=1),
            self._make_cc(32, leg=1, ord_=2),
        ]
        MockCtrl.objects.filter.return_value = [
            self._make_ctrl(31, 'P31'),
            self._make_ctrl(32, 'P32'),
        ]
        from results.services import get_class_controls
        seq, name_map = get_class_controls(cid=1, class_id=10)

        assert len(seq) == 2
        assert seq[0] == {'ctrl_id': 31, 'ctrl_name': '2-P31'}
        assert seq[1] == {'ctrl_id': 32, 'ctrl_name': '3-P32'}
        assert name_map[31] == 'P31'
        assert name_map[32] == 'P32'

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_points_retires_et_suffixe_tiret_conserve(self, MockCC, MockCtrl):
        """« (Np) » disparaît du libellé, « -N » reste, la map brute est intacte."""
        MockCC.objects.filter.return_value.order_by.return_value = [
            self._make_cc(222, leg=1, ord_=0),
            self._make_cc(100222, leg=1, ord_=1),
        ]
        MockCtrl.objects.filter.return_value = [
            self._make_ctrl(222, '222 (3p)'),
            self._make_ctrl(100222, '222 (3p)-1'),
        ]
        from results.services import get_class_controls
        seq, name_map = get_class_controls(cid=1, class_id=10)

        assert [c['ctrl_name'] for c in seq] == ['1-222', '2-222-1']
        assert name_map == {222: '222 (3p)', 100222: '222 (3p)-1'}

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_aucun_controle(self, MockCC, MockCtrl):
        """Catégorie sans contrôles → séquence vide."""
        MockCC.objects.filter.return_value.order_by.return_value = []
        from results.services import get_class_controls
        seq, name_map = get_class_controls(cid=1, class_id=10)
        assert seq == []
        assert name_map == {}

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_ctrl_inconnu_utilise_id_comme_nom(self, MockCC, MockCtrl):
        """Si un ctrl n'a pas de nom dans Mopcontrol, on utilise str(ctrl_id)."""
        MockCC.objects.filter.return_value.order_by.return_value = [
            self._make_cc(99, leg=1, ord_=1),
        ]
        MockCtrl.objects.filter.return_value = []  # aucun contrôle connu
        from results.services import get_class_controls
        seq, _ = get_class_controls(cid=1, class_id=10)
        assert seq[0]['ctrl_name'] == '2-99'

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_filtre_par_leg(self, MockCC, MockCtrl):
        """Le paramètre leg filtre sur la fraction demandée."""
        MockCC.objects.filter.return_value.filter.return_value.order_by.return_value = [
            self._make_cc(33, leg=2, ord_=1),
        ]
        MockCtrl.objects.filter.return_value = [self._make_ctrl(33, 'P33')]
        from results.services import get_class_controls
        seq, _ = get_class_controls(cid=1, class_id=10, leg=2)
        assert len(seq) == 1
        assert seq[0]['ctrl_id'] == 33


# ─── Tests get_controls_by_leg ────────────────────────────────────────────────

class TestGetControlsByLeg:
    """Vérifie le groupement des contrôles par fraction (relais)."""

    def _make_cc(self, ctrl, leg, ord_=1):
        cc = MagicMock()
        cc.ctrl = ctrl
        cc.leg  = leg
        cc.ord  = ord_
        return cc

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_groupement_par_fraction(self, MockCC, MockCtrl):
        MockCC.objects.filter.return_value.order_by.return_value = [
            self._make_cc(31, leg=1),
            self._make_cc(32, leg=1),
            self._make_cc(33, leg=2),
        ]
        MockCtrl.objects.filter.return_value = []
        from results.services import get_controls_by_leg
        by_leg, _ = get_controls_by_leg(cid=1, class_id=10)
        assert by_leg[1] == [31, 32]
        assert by_leg[2] == [33]

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_retourne_name_map(self, MockCC, MockCtrl):
        MockCC.objects.filter.return_value.order_by.return_value = [
            self._make_cc(31, leg=1),
        ]
        ctrl = MagicMock(); ctrl.id = 31; ctrl.name = 'P31'
        MockCtrl.objects.filter.return_value = [ctrl]
        from results.services import get_controls_by_leg
        _, name_map = get_controls_by_leg(cid=1, class_id=10)
        assert name_map[31] == 'P31'

    @patch('results.services.Mopcontrol')
    @patch('results.services.Mopclasscontrol')
    def test_vide_si_aucun_controle(self, MockCC, MockCtrl):
        MockCC.objects.filter.return_value.order_by.return_value = []
        from results.services import get_controls_by_leg
        by_leg, name_map = get_controls_by_leg(cid=1, class_id=10)
        assert by_leg == {}
        assert name_map == {}


# ─── Tests run_controls_only ──────────────────────────────────────────────────

class TestRunControlsOnly:
    """Filtrage des fourches : ne garder que les postes poinçonnés."""

    SEQ = [
        {'ctrl_id': 39, 'ctrl_name': '1-39'},
        {'ctrl_id': 47, 'ctrl_name': '2-47'},
        {'ctrl_id': 49, 'ctrl_name': '3-49'},
        {'ctrl_id': 87, 'ctrl_name': '9-87'},
        {'ctrl_id': 76, 'ctrl_name': '12-76'},
    ]

    def _call(self, punches):
        from results.services import run_controls_only
        return run_controls_only(self.SEQ, punches)

    def test_sous_sequence_garde_ordre_circuit(self):
        result = self._call({49: 100, 39: 50, 76: 300})
        assert [c['ctrl_id'] for c in result] == [39, 49, 76]

    def test_fourche_non_courue_masquee(self):
        """Postes d'une fourche non poinçonnés absents du résultat."""
        result = self._call({39: 50, 47: 80, 49: 100, 76: 300})
        ids = [c['ctrl_id'] for c in result]
        assert 87 not in ids
        assert ids == [39, 47, 49, 76]

    def test_libelles_conserves(self):
        result = self._call({49: 100})
        assert result == [{'ctrl_id': 49, 'ctrl_name': '3-49'}]

    def test_aucun_poincon_sequence_vide(self):
        assert self._call({}) == []

    def test_poincons_hors_circuit_ignores(self):
        """Un poinçon sur un poste hors circuit n'introduit pas de cellule."""
        result = self._call({999: 10, 49: 100})
        assert [c['ctrl_id'] for c in result] == [49]

    def test_sequence_vide(self):
        from results.services import run_controls_only
        assert run_controls_only([], {49: 100}) == []


# ─── Tests build_leg_matrix ───────────────────────────────────────────────────

class TestBuildLegMatrix:
    """Vérifie la construction de la matrice des temps de tronçon."""

    def _call(self, finishers, controls_seq, radio_map):
        from results.services import build_leg_matrix
        return build_leg_matrix(finishers, controls_seq, radio_map)

    def test_troncon_unique(self):
        """1 contrôle → 2 tronçons : départ→P31 et P31→arrivée."""
        c = make_competitor(1, rt=3000)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        matrix = self._call([c], controls_seq, radio_map)
        assert len(matrix) == 1
        assert matrix[0][0] == 1200          # départ → P31
        assert matrix[0][1] == 3000 - 1200   # P31 → arrivée

    def test_deux_controles(self):
        """P31=1200, P32=2500, arrivée=3600 → tronçons 1200, 1300, 1100."""
        c = make_competitor(1, rt=3600)
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        radio_map = {1: {31: 1200, 32: 2500}}
        matrix = self._call([c], controls_seq, radio_map)
        assert matrix[0][0] == 1200
        assert matrix[0][1] == 1300
        assert matrix[0][2] == 1100

    def test_poste_manquant_donne_none(self):
        """Si P31 est absent, le tronçon est None et les suivants aussi."""
        c = make_competitor(1, rt=3600)
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        radio_map = {1: {32: 2500}}   # P31 manquant
        matrix = self._call([c], controls_seq, radio_map)
        assert matrix[0][0] is None
        assert matrix[0][1] is None

    def test_deux_coureurs(self):
        """Deux coureurs → deux lignes dans la matrice."""
        c1 = make_competitor(1, rt=3000)
        c2 = make_competitor(2, rt=3600)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}, 2: {31: 1500}}
        matrix = self._call([c1, c2], controls_seq, radio_map)
        assert len(matrix) == 2
        assert matrix[0][0] == 1200
        assert matrix[1][0] == 1500

    def test_coureur_sans_radio(self):
        """Coureur sans aucun temps radio → tous les tronçons None."""
        c = make_competitor(1, rt=3000)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        matrix = self._call([c], controls_seq, {})
        assert matrix[0][0] is None

    def test_dernier_troncon_none_si_arrivee_invalide(self):
        """Si rt <= 0, le dernier tronçon (→arrivée) est None."""
        c = make_competitor(1, rt=0)
        c.is_ok = False
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        matrix = self._call([c], controls_seq, radio_map)
        assert matrix[0][1] is None


# ─── Tests compute_leg_refs ───────────────────────────────────────────────────

class TestComputeLegRefs:
    """Vérifie le calcul des temps de référence (top 25%) par tronçon."""

    def _call(self, leg_matrix, n_legs, top_fraction=0.25):
        from results.services import compute_leg_refs
        return compute_leg_refs(leg_matrix, n_legs, top_fraction)

    def test_top_25_pct_un_coureur(self):
        """Avec 1 coureur, la référence = son temps."""
        refs = self._call([[1200]], n_legs=1)
        assert refs[0] == 1200.0

    def test_top_25_pct_quatre_coureurs(self):
        """Top 25% de 4 coureurs = 1 coureur (le plus rapide)."""
        matrix = [[1000], [1200], [1400], [1600]]
        refs = self._call(matrix, n_legs=1)
        assert refs[0] == 1000.0

    def test_top_25_pct_moyenne_des_meilleurs(self):
        """Top 25% de 4 coureurs avec arrondi ceil → 1 coureur."""
        matrix = [[1000], [1100], [1200], [1300]]
        refs = self._call(matrix, n_legs=1)
        assert refs[0] == 1000.0

    def test_top_50_pct(self):
        """top_fraction=0.5 sur 4 coureurs → moyenne des 2 meilleurs."""
        matrix = [[1000], [1200], [1400], [1600]]
        refs = self._call(matrix, n_legs=1, top_fraction=0.5)
        assert refs[0] == pytest.approx((1000 + 1200) / 2)

    def test_none_exclus(self):
        """Les valeurs None sont ignorées dans le calcul de référence."""
        matrix = [[None], [1200], [1400], [1600]]
        refs = self._call(matrix, n_legs=1)
        assert refs[0] is not None

    def test_tous_none_renvoie_none(self):
        """Si tous les temps sont None, la référence est None."""
        matrix = [[None], [None]]
        refs = self._call(matrix, n_legs=1)
        assert refs[0] is None

    def test_deux_troncons_independants(self):
        """Chaque tronçon est calculé indépendamment."""
        matrix = [[1000, 2000], [1200, 1800]]
        refs = self._call(matrix, n_legs=2)
        assert refs[0] == 1000.0   # min du tronçon 0
        assert refs[1] == 1800.0   # min du tronçon 1


# ─── Tests build_abs_time_series ─────────────────────────────────────────────

class TestBuildAbsTimeSeries:
    """Vérifie la construction des séries de temps absolus pour le regroupement."""

    def _make_runner(self, id_, st, rt):
        c = make_competitor(id_, rt=rt)
        c.st = st
        return c

    def _call(self, runners, controls_seq, radio_map):
        from results.services import build_abs_time_series
        return build_abs_time_series(runners, controls_seq, radio_map)

    def test_sans_controles(self):
        """Coureur sans contrôle → 2 points : départ et arrivée."""
        c = self._make_runner(1, st=36000, rt=3600)
        series = self._call([c], [], {})
        assert len(series) == 1
        assert series[0]['points'][0] == 36000          # départ absolu
        assert series[0]['points'][1] == 36000 + 3600   # arrivée absolue

    def test_avec_controle(self):
        """Point intermédiaire = st + abs_radio."""
        c = self._make_runner(1, st=36000, rt=3600)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        series = self._call([c], controls_seq, radio_map)
        assert series[0]['points'][1] == 36000 + 1200

    def test_poste_manquant_donne_none(self):
        """Poste non pointé → None dans les points."""
        c = self._make_runner(1, st=36000, rt=3600)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        series = self._call([c], controls_seq, {})
        assert series[0]['points'][1] is None

    def test_coureur_sans_heure_depart_exclu(self):
        """Coureur avec st=0 doit être ignoré."""
        c = self._make_runner(1, st=0, rt=3600)
        series = self._call([c], [], {})
        assert series == []

    def test_has_finish_false_si_rt_invalide(self):
        """has_finish=False si rt <= 0."""
        c = self._make_runner(1, st=36000, rt=0)
        series = self._call([c], [], {})
        assert series[0]['has_finish'] is False
        assert series[0]['points'][-1] is None

    def test_deux_coureurs(self):
        """Deux coureurs → deux séries."""
        c1 = self._make_runner(1, st=36000, rt=3600)
        c2 = self._make_runner(2, st=37000, rt=4000)
        series = self._call([c1, c2], [], {})
        assert len(series) == 2


# ─── Tests _weighted_median ───────────────────────────────────────────────────

class TestWeightedMedian:
    """Vérifie le calcul de la médiane pondérée."""

    def _call(self, values_weights):
        from results.services import _weighted_median
        return _weighted_median(values_weights)

    def test_valeur_unique(self):
        assert self._call([(0.9, 1000)]) == pytest.approx(0.9)

    def test_deux_valeurs_egales_poids(self):
        """Médiane de (0.8, 1) et (1.0, 1) = 0.8 (premier à dépasser 50%)."""
        result = self._call([(0.8, 1), (1.0, 1)])
        assert result == pytest.approx(0.8)

    def test_poids_eleve_tire_mediane(self):
        """Valeur 0.9 avec poids élevé doit être la médiane."""
        result = self._call([(0.5, 1), (0.9, 100), (1.2, 1)])
        assert result == pytest.approx(0.9)

    def test_liste_vide_renvoie_none(self):
        assert self._call([]) is None

    def test_filtre_none_et_poids_zero(self):
        """Les entrées avec None ou poids=0 sont ignorées."""
        result = self._call([(None, 1000), (0.0, 0), (0.9, 500)])
        assert result == pytest.approx(0.9)

    def test_valeurs_triees(self):
        """Fonctionne même si les valeurs ne sont pas triées à l'entrée.
        Médiane de [0.8, 1.0, 1.2] avec poids égaux = 1.0 (valeur centrale)."""
        result = self._call([(1.2, 1), (0.8, 1), (1.0, 1)])
        assert result == pytest.approx(1.0)


# ─── Tests compute_error_estimates ───────────────────────────────────────────

class TestComputeErrorEstimates:
    """Vérifie l'estimation des erreurs par tronçon."""

    def _call(self, finishers, controls_seq, radio_map):
        from results.services import compute_error_estimates
        return compute_error_estimates(finishers, controls_seq, radio_map)

    def test_coureur_parfait_pas_derreur(self):
        """Un coureur unique est sa propre référence → erreur ~0."""
        c = make_competitor(1, rt=3600)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        errors = self._call([c], controls_seq, radio_map)
        assert 1 in errors
        assert len(errors[1]) == 2  # 1 control + finish leg
        # Avec un seul coureur il est sa propre référence → erreur nulle ou quasi
        e = errors[1][0]
        assert e['error_time'] is not None
        assert abs(e['error_time']) < 1   # quasi zéro en dixièmes

    def test_coureur_lent_a_erreur_positive(self):
        """Coureur lent par rapport à la référence → error_time > 0."""
        c_rapide = make_competitor(1, rt=3000, name='Rapide')
        c_lent   = make_competitor(2, rt=6000, name='Lent')
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        # c_rapide : P31=1000 ; c_lent : P31=3000
        radio_map = {1: {31: 1000}, 2: {31: 3000}}
        errors = self._call([c_rapide, c_lent], controls_seq, radio_map)
        # Le coureur lent devrait avoir une erreur positive sur P31
        assert errors[2][0]['error_time'] is not None

    def test_poste_manquant_donne_none(self):
        """Tronçon invalide (radio absent) → error_time=None."""
        c = make_competitor(1, rt=3600)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        errors = self._call([c], controls_seq, {})
        assert errors[1][0]['error_time'] is None
        assert errors[1][0]['error_pct']  is None

    def test_longueur_liste_erreurs(self):
        """La liste d'erreurs doit avoir autant d'entrées que de contrôles."""
        c = make_competitor(1, rt=3600)
        controls_seq = [
            {'ctrl_id': 31, 'ctrl_name': 'P31'},
            {'ctrl_id': 32, 'ctrl_name': 'P32'},
        ]
        radio_map = {1: {31: 1200, 32: 2500}}
        errors = self._call([c], controls_seq, radio_map)
        assert len(errors[1]) == 3  # 2 controls + finish leg

    def test_pas_de_finishers(self):
        """Aucun classé → résultat vide."""
        errors = self._call([], [], {})
        assert errors == {}

    def test_structure_champs_retournes(self):
        """Chaque entrée doit avoir les clés error_time et error_pct."""
        c = make_competitor(1, rt=3600)
        controls_seq = [{'ctrl_id': 31, 'ctrl_name': 'P31'}]
        radio_map    = {1: {31: 1200}}
        errors = self._call([c], controls_seq, radio_map)
        assert 'error_time' in errors[1][0]
        assert 'error_pct'  in errors[1][0]


# ─── Tests competition_visible ─────────────────────────────────────────────────

class TestCompetitionVisible:
    """Toutes les branches de competition_visible (DB mockée)."""

    @staticmethod
    def _call(cfg):
        """cfg : CompetitionConfig retourné par la requête (None = pas de ligne)."""
        with patch('results.services.CompetitionConfig') as MockCfg:
            MockCfg.objects.filter.return_value.first.return_value = cfg
            from results.services import competition_visible
            return competition_visible(42)

    @staticmethod
    def _config(**kwargs):
        from results.models import CompetitionConfig
        return CompetitionConfig(cid=42, **kwargs)

    def test_visible_si_ligne_non_supprimee_et_visible(self):
        assert self._call(self._config(visible=True, deleted=False)) is True

    def test_cachee_si_visible_a_zero(self):
        assert self._call(self._config(visible=False, deleted=False)) is False

    def test_cachee_si_supprimee(self):
        assert self._call(self._config(visible=True, deleted=True)) is False

    def test_visible_si_aucune_ligne(self):
        """Course créée dans MeOS sans config côté site → visible."""
        assert self._call(None) is True

    @patch('results.services.CompetitionConfig')
    def test_cachee_si_erreur_db(self, MockCfg):
        """Fail closed : une erreur DB ne doit jamais exposer une course."""
        MockCfg.objects.filter.side_effect = Exception('db down')
        from results.services import competition_visible
        assert competition_visible(42) is False


# ─── _num_or_none ──────────────────────────────────────────────────────────────

class TestNumOrNone:
    """_num_or_none : vrai nombre → valeur, bool/mock/None → None."""

    def test_entier_et_float_retournes(self):
        from results.services import _num_or_none
        assert _num_or_none(3) == 3
        assert _num_or_none(2.5) == 2.5
        assert _num_or_none(0) == 0

    def test_bool_est_exclu(self):
        from results.services import _num_or_none
        assert _num_or_none(True) is None
        assert _num_or_none(False) is None

    def test_none_et_non_numerique_retourne_none(self):
        from results.services import _num_or_none
        assert _num_or_none(None) is None
        assert _num_or_none('12') is None
        assert _num_or_none(MagicMock()) is None
