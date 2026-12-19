# -*- coding: utf-8 -*-
"""Couche de calcul pour les analyses des courses au score (rogaining).

En course au score, l'ordre des postes n'est pas imposé : comparer le
« tronçon n » de deux coureurs n'a aucun sens. L'unité d'analyse est le
**déroulé** : le couple ordonné (poste de départ, poste d'arrivée) tel que
réellement parcouru par un coureur. Un tronçon parcouru en sens inverse est
un déroulé distinct.

Toutes les fonctions de ce module sont pures (aucun accès DB) afin d'être
testées unitairement et réutilisées par les vues d'analyse (graphe des
postes, heatmap des temps perdus, efficacité points/temps).

Conventions :
  - les temps radio (``mopRadio.rt``) et ``rt`` sont en dixièmes de seconde ;
  - le pseudo-nœud ``START_NODE`` représente le départ (temps 0) et
    ``FINISH_NODE`` l'arrivée (temps total ``rt`` du coureur) ;
  - un poste poinçonné avec un temps <= 0 est ignoré (donnée invalide).
"""

from statistics import median

from .services import entry_score, extract_control_points

START_NODE = 'start'
FINISH_NODE = 'finish'

# Nombre minimal de coureurs sur un déroulé pour un temps de référence fiable
MIN_SHARED_RUNNERS = 3


def leg_key(leg):
    """Clé hashable d'un déroulé : (poste départ, poste arrivée)."""
    return (leg['from'], leg['to'])


def build_runner_legs(radios, rt=None):
    """Construit le déroulé d'un coureur à partir de ses temps radio.

    Args:
        radios: dict ``{ctrl_id: rt}`` (cf. ``get_radio_map``) ; les entrées
            avec ``rt <= 0`` ou ``None`` sont ignorées.
        rt: temps total du coureur (dixièmes), ou None/négatif si non classé.
            S'il est supérieur au dernier poste poinçonné, un tronçon final
            vers l'arrivée est ajouté.

    Returns:
        list de dicts ``{'from', 'to', 'time'}``, ordonnés dans le sens du
        parcours. ``from`` vaut ``START_NODE`` pour le premier tronçon.
    """
    punches = sorted(
        ((ctrl, t) for ctrl, t in (radios or {}).items()
         if t is not None and t > 0),
        key=lambda p: p[1],
    )
    legs = []
    prev_id, prev_t = START_NODE, 0
    for ctrl, t in punches:
        legs.append({'from': prev_id, 'to': ctrl, 'time': t - prev_t})
        prev_id, prev_t = ctrl, t
    if rt is not None and rt > 0 and rt > prev_t:
        legs.append({'from': prev_id, 'to': FINISH_NODE, 'time': rt - prev_t})
    return legs


def build_legs_by_runner(runners, radio_map):
    """Déroulé de chaque coureur : ``{runner_id: [legs]}``.

    ``runners`` : itérable d'objets coureurs (attributs ``id`` et ``rt``).
    """
    return {
        c.id: build_runner_legs(radio_map.get(c.id, {}), getattr(c, 'rt', None))
        for c in runners
    }


def compute_splits_chronological(runner_id, controls_seq, radio_map):
    """Temps intermédiaires d'un coureur en course au score, dans l'ordre
    réel des poinçonnements (chronologique).

    L'ordre des postes n'étant pas imposé, les tronçons sont calculés entre
    poinçons successifs **dans le temps** : les temps d'interposte ne sont
    jamais négatifs. Chaque cellule porte en outre ``ctrl_id``, utilisé pour
    les meilleurs temps / rangs par poste (cf. ``mark_score_splits``).

    Args:
        runner_id: identifiant du coureur.
        controls_seq: liste des postes du circuit (``ctrl_id``/``ctrl_name``),
            utilisée uniquement pour les libellés.
        radio_map: ``{runner_id: {ctrl_id: rt}}`` (temps absolus, dixièmes).

    Returns:
        list de dicts (mêmes clés que ``services.compute_splits`` +
        ``ctrl_id``), ordonnés par temps de poinçonnage croissant. Le
        tronçon « Arrivée » n'est PAS ajouté (l'appelant le construit via
        ``services.build_finish_split``).
    """
    from .models import format_time

    radios = radio_map.get(runner_id, {})
    names = {c['ctrl_id']: c['ctrl_name'] for c in controls_seq}
    punches = sorted(
        (t, ctrl_id) for ctrl_id, t in radios.items() if t is not None and t > 0
    )
    splits = []
    prev = 0
    for abs_t, ctrl_id in punches:
        leg = abs_t - prev
        splits.append({
            'ctrl_id':   ctrl_id,
            'ctrl_name': names.get(ctrl_id, str(ctrl_id)),
            'abs_time':  format_time(abs_t),
            'leg_time':  format_time(leg),
            'leg_raw':   leg,
            'abs_raw':   abs_t,
            'neg_leg':   False,
            'is_best':   False,
            'leg_rank':  None,
            'abs_rank':  None,
        })
        prev = abs_t
    return splits


def mark_score_splits(finishers, all_results):
    """Meilleur temps et rangs **par poste** (course au score).

    L'ordre des postes varie d'un coureur à l'autre : on ne compare pas les
    tronçons par position dans la ligne (comme ``mark_best_splits`` /
    ``rank_splits``), mais par poste (``ctrl_id`` de chaque cellule).
    """
    from .services import build_rank_map

    fin_by_ctrl = {}
    for c in finishers:
        for sp in c.splits:
            cid_ = sp.get('ctrl_id')
            if cid_ is not None:
                fin_by_ctrl.setdefault(cid_, []).append((c.id, sp))
    stats = {}
    for cid_, items in fin_by_ctrl.items():
        leg_times = sorted(
            (sp['leg_raw'], rid) for rid, sp in items
            if sp['leg_raw'] is not None and sp['leg_raw'] > 0
        )
        abs_times = sorted(
            (sp['abs_raw'], rid) for rid, sp in items
            if sp['abs_raw'] is not None
        )
        stats[cid_] = {
            'best': leg_times[0][0] if leg_times else None,
            'leg_rank': build_rank_map(leg_times),
            'abs_rank': build_rank_map(abs_times),
        }
    for c in all_results:
        for sp in c.splits:
            st = stats.get(sp.get('ctrl_id'))
            if st is None:
                continue
            if st['best'] is not None and sp['leg_raw'] == st['best']:
                sp['is_best'] = True
            sp['leg_rank'] = st['leg_rank'].get(c.id)
            sp['abs_rank'] = st['abs_rank'].get(c.id)


def build_runner_paths(legs_by_runner):
    """Chemin ordonné des nœuds visités par chaque coureur.

    Args:
        legs_by_runner: ``{runner_id: [legs]}`` (cf. ``build_legs_by_runner``).

    Returns:
        ``{runner_id: [node_id, ...]}`` — du départ (``START_NODE``) aux
        postes poinçonnés dans l'ordre, jusqu'à l'arrivée (``FINISH_NODE``)
        quand le tronçon final existe ; liste vide sans aucun tronçon.
    """
    paths = {}
    for rid, legs in legs_by_runner.items():
        if legs:
            paths[rid] = [legs[0]['from']] + [leg['to'] for leg in legs]
        else:
            paths[rid] = []
    return paths


def compute_leg_stats(legs_by_runner):
    """Statistiques par déroulé, agrégées sur tous les coureurs.

    Returns:
        dict ``{key: {'n', 'times', 'best', 'median', 'mean'}}`` où ``key``
        est ``(from, to)``. ``best``/``median``/``mean`` en dixièmes de seconde.
    """
    buckets = {}
    for legs in legs_by_runner.values():
        for leg in legs:
            buckets.setdefault(leg_key(leg), []).append(leg['time'])
    stats = {}
    for key, times in buckets.items():
        times = sorted(times)
        stats[key] = {
            'n': len(times),
            'times': times,
            'best': times[0],
            'median': median(times),
            'mean': sum(times) / len(times),
        }
    return stats


def order_leg_columns(leg_stats, legs_by_runner):
    """Ordre d'affichage des colonnes de la heatmap.

    Les déroulés les plus partagés d'abord (branche majoritaire), les liens
    à égalité dans l'ordre de première apparition dans les parcours.
    """
    first_seen = {}
    order = 0
    for legs in legs_by_runner.values():
        for leg in legs:
            key = leg_key(leg)
            if key not in first_seen:
                first_seen[key] = order
                order += 1
    return sorted(
        leg_stats.keys(),
        key=lambda k: (-leg_stats[k]['n'], first_seen.get(k, 0)),
    )


def compute_heatmap(runners, radio_map, leg_stats=None, min_shared=MIN_SHARED_RUNNERS):
    """Heatmap des temps perdus par déroulé (lignes = coureurs, colonnes = déroulés).

    Args:
        runners: liste d'objets coureurs (``id``, ``name``, ``org``, ``stat``,
            ``rt``, ``is_ok``).
        radio_map: ``{runner_id: {ctrl_id: rt}}``.
        leg_stats: résultat de ``compute_leg_stats`` (recalculé sinon).
        min_shared: seuil de coureurs pour un temps de référence « fiable ».

    Returns:
        dict ``{'columns', 'rows'}`` :
          - ``columns`` : liste ordonnée de dicts ``{'key', 'n', 'best',
            'median', 'shared'}`` (``shared`` = au moins ``min_shared``
            coureurs) ;
          - ``rows`` : un dict par coureur ``{'id', 'name', 'org', 'stat',
            'is_ok', 'rt', 'cells', 'total_loss'}`` où ``cells`` associe à
            chaque clé de colonne une cellule ``{'state', 'time', 'loss',
            'pct', 'rank'}`` :
              - ``state='ok'``   : déroulé parcouru, référence disponible ;
              - ``state='solo'`` : déroulé parcouru par un seul coureur (pas de
                référence fiable : temps brut affiché, pas de comparaison) ;
              - ``state='miss'`` : déroulé non parcouru par ce coureur ;
              - ``state='na'``   : coureur non classé (PM, abandon, DSQ…).
            ``loss`` = écart en dixièmes au meilleur temps du déroulé,
            ``pct`` = pourcentage derrière le meilleur, ``rank`` = rang sur
            le déroulé.
    """
    legs_by_runner = build_legs_by_runner(runners, radio_map)
    if leg_stats is None:
        leg_stats = compute_leg_stats(legs_by_runner)
    columns_keys = order_leg_columns(leg_stats, legs_by_runner)

    columns = [
        {
            'key': key,
            'n': leg_stats[key]['n'],
            'best': leg_stats[key]['best'],
            'median': leg_stats[key]['median'],
            'shared': leg_stats[key]['n'] >= min_shared,
        }
        for key in columns_keys
    ]

    # Rang sur chaque déroulé (1 = meilleur temps)
    leg_ranks = {}
    for key in columns_keys:
        timed = sorted(
            ((rid, leg['time'])
             for rid, legs in legs_by_runner.items()
             for leg in legs
             if leg_key(leg) == key),
            key=lambda x: x[1],
        )
        leg_ranks[key] = {rid: i + 1 for i, (rid, _) in enumerate(timed)}

    rows = []
    for c in runners:
        legs = legs_by_runner.get(c.id, [])
        cells = {}
        total_loss = 0
        is_ok = bool(getattr(c, 'is_ok', False))
        for col in columns:
            key = col['key']
            if not is_ok:
                cells[key] = {'state': 'na', 'time': None, 'loss': None,
                              'pct': None, 'rank': None}
                continue
            leg = next((l for l in legs if leg_key(l) == key), None)
            if leg is None:
                cells[key] = {'state': 'miss', 'time': None, 'loss': None,
                              'pct': None, 'rank': None}
                continue
            best = col['best']
            loss = leg['time'] - best
            pct = (loss * 100.0 / best) if best > 0 else None
            if col['shared']:
                total_loss += max(loss, 0)
            cells[key] = {
                'state': 'ok' if col['shared'] else 'solo',
                'time': leg['time'],
                'loss': loss,
                'pct': pct,
                'rank': leg_ranks[key].get(c.id),
            }
        rows.append({
            'id': c.id, 'name': c.name, 'org': c.org,
            'stat': getattr(c, 'stat', 0), 'is_ok': is_ok,
            'rt': getattr(c, 'rt', None),
            'cells': cells, 'total_loss': total_loss,
        })
    return {'columns': columns, 'rows': rows}


def build_graph_data(legs_by_runner, control_name_map):
    """Graphe orienté des postes réellement parcourus.

    Args:
        legs_by_runner: ``{runner_id: [legs]}`` (cf. ``build_legs_by_runner``).
        control_name_map: ``{ctrl_id: nom brut MeOS}`` (ex. ``"222 (3p)"``).

    Returns:
        dict ``{'nodes', 'edges'}`` :
          - ``nodes`` : liste de ``{'id', 'label', 'points', 'kind'}`` où
            ``kind`` vaut ``'start'``, ``'finish'`` ou ``'control'`` ;
          - ``edges`` : liste de ``{'from', 'to', 'n', 'best', 'median',
            'mean_loss'}`` (un arc par déroulé parcouru par au moins un
            coureur ; le sens inverse est un arc distinct).
    """
    from .services import format_control_label

    leg_stats = compute_leg_stats(legs_by_runner)
    node_ids = set()
    for key in leg_stats:
        node_ids.add(key[0])
        node_ids.add(key[1])

    def node_entry(node_id):
        if node_id == START_NODE:
            return {'id': START_NODE, 'label': None, 'points': 0, 'kind': 'start'}
        if node_id == FINISH_NODE:
            return {'id': FINISH_NODE, 'label': None, 'points': 0, 'kind': 'finish'}
        name = control_name_map.get(node_id, str(node_id))
        return {
            'id': node_id,
            'label': format_control_label(name),
            'points': extract_control_points(name),
            'kind': 'control',
        }

    nodes = [node_entry(n) for n in sorted(node_ids, key=_node_sort_key)]

    edges = []
    for key in sorted(leg_stats.keys(), key=lambda k: (-leg_stats[k]['n'], _node_sort_key(k[0]), _node_sort_key(k[1]))):
        st = leg_stats[key]
        times = st['times']
        best = st['best']
        edges.append({
            'from': key[0], 'to': key[1],
            'n': st['n'], 'best': best, 'median': st['median'],
            'mean_loss': sum(t - best for t in times) / len(times),
        })
    return {'nodes': nodes, 'edges': edges}


def _node_sort_key(node_id):
    """Tri déterministe : départ, postes (id croissant), arrivée."""
    if node_id == START_NODE:
        return (0, 0)
    if node_id == FINISH_NODE:
        return (2, 0)
    return (1, node_id if isinstance(node_id, int) else 0)


def compute_efficiency(runners, controls_seq, control_name_map, radio_map):
    """Efficacité d'une course au score : points rapportés au temps de course.

    Args:
        runners: liste d'objets coureurs.
        controls_seq / control_name_map / radio_map: cf. ``services``.

    Returns:
        liste de dicts ``{'id', 'name', 'org', 'is_ok', 'rt', 'score',
        'points_per_min'}`` triés par score décroissant puis temps croissant
        (classement officiel d'une course au score). ``points_per_min`` est
        nul si le temps est inconnu. Les points d'un poste viennent du
        libellé MeOS (ex. « 222 (3p) »).
    """
    rows = []
    for c in runners:
        # Score remonté par le MOP (attribut score) prioritaire, sinon
        # calcul depuis les libellés de postes « 222 (3p) ».
        score = entry_score(c, controls_seq, control_name_map, radio_map)
        rt = getattr(c, 'rt', None)
        is_ok = bool(getattr(c, 'is_ok', False))
        ppm = (score * 600.0 / rt) if (is_ok and rt and rt > 0) else None
        rows.append({
            'id': c.id, 'name': c.name, 'org': c.org,
            'is_ok': is_ok, 'rt': rt if is_ok else None,
            'score': score, 'points_per_min': ppm,
        })
    rows.sort(key=lambda r: (-r['score'], r['rt'] if r['rt'] is not None else 0, r['name'].lower()))
    return rows
