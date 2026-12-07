/**
 * Graphe des postes d'une course au score (rogaining).
 *
 * JavaScript vanilla, rendu SVG : nœuds = postes (+ départ/arrivée),
 * arcs = déroulés réellement parcourus. Disposition déterministe par
 * colonnes (profondeur = plus long chemin depuis le départ), sans
 * coordonnées GPS. Un arc parcouru dans les deux sens forme deux arcs
 * incurvés distincts. Clic sur un arc → heatmap filtrée sur ce tronçon.
 *
 * Les fonctions de calcul (computeDepths, computeLayout, edgePath) sont
 * exportées pour les tests Jest (module.exports) et pour le navigateur
 * (window.ScoreGraph).
 */
(function (global) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var COL_W = 180;
  var ROW_H = 70;
  var MARGIN = 50;
  var NODE_R = 24;

  /**
   * Profondeur de chaque nœud = longueur du plus long chemin depuis le
   * départ (relaxation itérative, déterministe). Les nœuds isolés ou non
   * atteints retombent à 0.
   */
  function computeDepths(nodes, edges) {
    var depth = {};
    nodes.forEach(function (n) { depth[n.id] = (n.id === 'start') ? 0 : -1; });
    var changed = true;
    var guard = 0;
    var maxIter = nodes.length + 2;
    while (changed && guard < maxIter) {
      changed = false;
      guard += 1;
      edges.forEach(function (e) {
        if (depth[e.from] >= 0 && depth[e.from] + 1 > depth[e.to]) {
          depth[e.to] = depth[e.from] + 1;
          changed = true;
        }
      });
    }
    nodes.forEach(function (n) { if (depth[n.id] < 0) depth[n.id] = 0; });
    return depth;
  }

  /**
   * Disposition en colonnes : x = profondeur, y = rang dans la colonne.
   * Retourne { positions: {id: {x, y}}, width, height }.
   */
  function computeLayout(nodes, edges) {
    var depth = computeDepths(nodes, edges);
    var cols = {};
    nodes.forEach(function (n) {
      var d = depth[n.id];
      if (!cols[d]) cols[d] = [];
      cols[d].push(n.id);
    });
    var depths = Object.keys(cols).map(Number);
    var maxDepth = depths.length ? Math.max.apply(null, depths) : 0;
    var positions = {};
    var maxRows = 1;
    depths.forEach(function (d) {
      var arr = cols[d];
      maxRows = Math.max(maxRows, arr.length);
      arr.forEach(function (id, i) {
        positions[id] = {
          x: MARGIN + d * COL_W,
          y: MARGIN + i * ROW_H + ROW_H / 2
        };
      });
    });
    return {
      positions: positions,
      width: MARGIN * 2 + maxDepth * COL_W + NODE_R * 2,
      height: MARGIN * 2 + maxRows * ROW_H
    };
  }

  /**
   * Tracé d'un arc en courbe de Bézier quadratique. Si l'arc inverse
   * existe (`reverse`), la courbe est plus prononcée pour séparer les
   * deux sens ; sinon légère courbure.
   */
  function edgePath(p1, p2, reverse) {
    var mx = (p1.x + p2.x) / 2;
    var my = (p1.y + p2.y) / 2;
    var dx = p2.x - p1.x;
    var dy = p2.y - p1.y;
    var len = Math.sqrt(dx * dx + dy * dy) || 1;
    var off = reverse ? 30 : 8;
    var cx = mx - (dy / len) * off;
    var cy = my + (dx / len) * off;
    return {
      d: 'M' + p1.x + ' ' + p1.y + ' Q' + cx + ' ' + cy + ' ' + p2.x + ' ' + p2.y,
      cx: cx,
      cy: cy
    };
  }

  function edgeWidth(n) {
    return 1.5 + Math.min(n, 12) * 0.9;
  }

  function el(name, attrs, parent) {
    var node = document.createElementNS(SVG_NS, name);
    Object.keys(attrs || {}).forEach(function (k) {
      node.setAttribute(k, attrs[k]);
    });
    if (parent) parent.appendChild(node);
    return node;
  }

  function init(options) {
    var container = document.getElementById(options.containerId);
    if (!container || !options.data) return;
    var data = options.data;
    var strings = options.strings || {};
    var layout = computeLayout(data.nodes, data.edges);
    var pos = layout.positions;

    var hasReverse = {};
    data.edges.forEach(function (e) { hasReverse[e.to + '→' + e.from] = true; });

    var svg = el('svg', {
      viewBox: '0 0 ' + layout.width + ' ' + layout.height,
      width: '100%',
      'class': 'score-graph-svg',
      role: 'img'
    }, container);

    var defs = el('defs', {}, svg);
    var marker = el('marker', {
      id: 'scoreGraphArrow',
      viewBox: '0 0 10 10',
      refX: '9', refY: '5',
      markerWidth: '7', markerHeight: '7',
      orient: 'auto-start-reverse'
    }, defs);
    el('path', { d: 'M0,0 L10,5 L0,10 z', 'class': 'score-graph-arrow' }, marker);

    data.edges.forEach(function (e) {
      var p1 = pos[e.from];
      var p2 = pos[e.to];
      if (!p1 || !p2) return;
      var reverse = !!hasReverse[e.from + '→' + e.to];
      var path = edgePath(p1, p2, reverse);
      var title = e.label + ' — ' + (strings.best || 'best') + ' ' + e.best_fmt +
        ' · ' + (strings.median || 'médian') + ' ' + e.median_fmt +
        ' · ' + e.n + ' ' + (strings.runners || 'coureurs');
      var g = el('g', { 'class': 'score-graph-edge', tabindex: '0', role: 'link' }, svg);
      el('title', {}, g).textContent = title;
      el('path', {
        d: path.d,
        'class': 'score-graph-edge-path',
        'stroke-width': edgeWidth(e.n),
        'marker-end': 'url(#scoreGraphArrow)'
      }, g);
      var label = el('text', {
        x: path.cx, y: path.cy - 6,
        'class': 'score-graph-edge-label',
        'text-anchor': 'middle'
      }, g);
      label.textContent = e.label + '  ★' + e.best_fmt;
      g.addEventListener('click', function () {
        if (options.heatmapUrl) {
          window.location.href = options.heatmapUrl + '?leg=' + encodeURIComponent(e.key);
        }
      });
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' && options.heatmapUrl) {
          window.location.href = options.heatmapUrl + '?leg=' + encodeURIComponent(e.key);
        }
      });
    });

    data.nodes.forEach(function (n) {
      var p = pos[n.id];
      if (!p) return;
      var g = el('g', { 'class': 'score-graph-node score-graph-node-' + n.kind }, svg);
      var label = n.label || n.id;
      el('title', {}, g).textContent = label +
        (n.points ? ' (' + n.points + 'p)' : '');
      el('circle', { cx: p.x, cy: p.y, r: NODE_R, 'class': 'score-graph-node-circle' }, g);
      var text = el('text', {
        x: p.x, y: p.y + 4,
        'class': 'score-graph-node-label',
        'text-anchor': 'middle'
      }, g);
      text.textContent = label;
    });
  }

  var api = {
    computeDepths: computeDepths,
    computeLayout: computeLayout,
    edgePath: edgePath,
    edgeWidth: edgeWidth,
    init: init
  };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  global.ScoreGraph = api;
})(typeof window !== 'undefined' ? window : globalThis);
