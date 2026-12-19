/**
 * Graphe des postes d'une course au score (rogaining).
 *
 * JavaScript vanilla, rendu SVG : nœuds = postes (+ départ/arrivée),
 * arcs = déroulés réellement parcourus. Disposition déterministe par
 * colonnes (profondeur = plus court chemin depuis le départ, en nombre de
 * tronçons — le graphe d'une course au score peut contenir des cycles,
 * un aller-retour entre deux postes, où le « plus long chemin » n'existe
 * pas), sans coordonnées GPS. Les colonnes occupées sont réparties
 * uniformément sur toute la largeur disponible. Un arc parcouru dans les
 * deux sens forme deux arcs incurvés distincts. Clic sur un arc → heatmap
 * filtrée sur ce tronçon.
 *
 * Le graphe occupe toute la largeur de son conteneur : la largeur des
 * colonnes est recalculée à partir de la largeur mesurée (et au
 * redimensionnement via ResizeObserver). Un sélecteur de coureur
 * (runnerSelectId) met en évidence le cheminement d'un coureur sur le
 * graphe (les arcs et nœuds empruntés passent en couleur accent).
 *
 * Les fonctions de calcul (computeDepths, computeLayout, edgePath,
 * runnerPathEdges, findRunner) sont exportées pour les tests Jest
 * (module.exports) et pour le navigateur (window.ScoreGraph).
 */
(function (global) {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var COL_W = 180;
  var MIN_COL_W = 110;
  var ROW_H = 70;
  var MARGIN = 50;
  var NODE_R = 24;
  var EDGE_W = 2.5;   // épaisseur uniforme de tous les arcs
  var ARROW = 9;      // taille fixe de la flèche (userSpaceOnUse)

  /**
   * Profondeur de chaque nœud = nombre minimal de tronçons depuis le
   * départ (parcours en largeur, déterministe). En course au score le
   * graphe peut contenir des cycles (aller-retour entre deux postes) :
   * le « plus long chemin » n'y est pas défini, le plus court l'est.
   * Les nœuds isolés ou non atteints retombent à 0.
   */
  function computeDepths(nodes, edges) {
    var depth = {};
    nodes.forEach(function (n) { depth[n.id] = (n.id === 'start') ? 0 : -1; });
    var adj = {};
    edges.forEach(function (e) {
      (adj[e.from] = adj[e.from] || []).push(e.to);
    });
    var queue = (depth['start'] === 0) ? ['start'] : [];
    var seen = { 'start': true };
    while (queue.length) {
      var cur = queue.shift();
      (adj[cur] || []).forEach(function (nxt) {
        if (!seen[nxt]) {
          seen[nxt] = true;
          depth[nxt] = depth[cur] + 1;
          queue.push(nxt);
        }
      });
    }
    nodes.forEach(function (n) { if (depth[n.id] < 0) depth[n.id] = 0; });
    return depth;
  }

  /**
   * Disposition en colonnes : x = rang de la colonne de profondeur,
   * y = rang dans la colonne. Seules les colonnes **occupées** sont
   * réparties uniformément sur la largeur : aucune colonne vide au
   * milieu. opts.width (optionnel) : largeur cible en px — la largeur de
   * colonne s'adapte pour que le graphe occupe exactement cette largeur
   * (bornée par MIN_COL_W ; en dessous, le SVG est réduit par
   * max-width: 100%).
   * Retourne { positions: {id: {x, y}}, width, height }.
   */
  function computeLayout(nodes, edges, opts) {
    var target = (opts && opts.width) || 0;
    var depth = computeDepths(nodes, edges);
    var cols = {};
    nodes.forEach(function (n) {
      var d = depth[n.id];
      if (!cols[d]) cols[d] = [];
      cols[d].push(n.id);
    });
    // rang des colonnes occupées (profondeurs triées) → colonnes compactées
    var depths = Object.keys(cols).map(Number).sort(function (a, b) { return a - b; });
    var colIndex = {};
    depths.forEach(function (d, i) { colIndex[d] = i; });
    var nCols = depths.length;
    var colW = COL_W;
    if (target > 0 && nCols > 1) {
      colW = Math.max(MIN_COL_W, (target - MARGIN * 2 - NODE_R * 2) / (nCols - 1));
    }
    var positions = {};
    var maxRows = 1;
    depths.forEach(function (d) {
      var arr = cols[d];
      maxRows = Math.max(maxRows, arr.length);
      arr.forEach(function (id, i) {
        positions[id] = {
          x: MARGIN + colIndex[d] * colW,
          y: MARGIN + i * ROW_H + ROW_H / 2
        };
      });
    });
    return {
      positions: positions,
      width: MARGIN * 2 + (nCols - 1) * colW + NODE_R * 2,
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

  /**
   * Rognage d'un segment aux bords des nœuds : l'arc démarre à la bordure
   * du nœud de départ et sa flèche se termine à la bordure du nœud
   * d'arrivée (le marqueur a une taille fixe, non proportionnelle à
   * l'épaisseur du trait).
   */
  function trimSegment(p1, p2) {
    var dx = p2.x - p1.x;
    var dy = p2.y - p1.y;
    var len = Math.sqrt(dx * dx + dy * dy) || 1;
    var ux = dx / len;
    var uy = dy / len;
    return {
      a: { x: p1.x + ux * NODE_R, y: p1.y + uy * NODE_R },
      b: { x: p2.x - ux * (NODE_R + ARROW), y: p2.y - uy * (NODE_R + ARROW) }
    };
  }

  /**
   * Paires d'arcs (from → to) successives d'un chemin de nœuds
   * (ex. ['start', 31, 'finish'] → [{from:'start',to:31},{from:31,to:'finish'}]).
   */
  function runnerPathEdges(path) {
    var pairs = [];
    for (var i = 0; i + 1 < (path || []).length; i++) {
      pairs.push({ from: path[i], to: path[i + 1] });
    }
    return pairs;
  }

  /** Coureur correspondant à la valeur du sélecteur (id comparé en chaîne). */
  function findRunner(runners, id) {
    var wanted = String(id);
    for (var i = 0; i < (runners || []).length; i++) {
      if (String(runners[i].id) === wanted) return runners[i];
    }
    return null;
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
    var runners = options.runners || [];

    var hasReverse = {};
    data.edges.forEach(function (e) { hasReverse[e.to + '→' + e.from] = true; });

    var svg = null;
    var state = { pos: {}, edgeEls: {}, nodeEls: {}, runnerId: null };

    function clearPath() {
      if (svg) {
        svg.classList.remove('has-path');
      }
      Object.keys(state.edgeEls).forEach(function (k) {
        state.edgeEls[k].classList.remove('on-path');
      });
      Object.keys(state.nodeEls).forEach(function (k) {
        state.nodeEls[k].classList.remove('on-path');
      });
    }

    /** Trace le cheminement du coureur sur le graphe (polyligne + arcs/nœuds surlignés). */
    function drawPath(runnerId) {
      clearPath();
      if (!svg) return;
      var runner = findRunner(runners, runnerId);
      if (!runner || !runner.path || runner.path.length < 2) return;
      // Pas de polyligne superposée : seuls les arcs empruntés par le
      // coureur passent en évidence (classe on-path → couleur accent)
      runnerPathEdges(runner.path).forEach(function (pair) {
        var g = state.edgeEls[pair.from + '→' + pair.to];
        if (g) {
          g.classList.add('on-path');
          el('title', {}, g).textContent =
            (strings.runnerPath || 'Chemin du coureur') + ' : ' + (runner.name || runner.id);
        }
      });
      runner.path.forEach(function (id) {
        var n = state.nodeEls[String(id)];
        if (n) n.classList.add('on-path');
      });
      svg.classList.add('has-path');
    }

    /** (Re)dessine le graphe en l'adaptant à la largeur actuelle du conteneur. */
    function render() {
      var w = container.clientWidth;
      var layout = (w && w > 0)
        ? computeLayout(data.nodes, data.edges, { width: w })
        : computeLayout(data.nodes, data.edges);
      container.innerHTML = '';
      state.pos = layout.positions;
      state.edgeEls = {};
      state.nodeEls = {};

      svg = el('svg', {
        viewBox: '0 0 ' + layout.width + ' ' + layout.height,
        width: '100%',
        'class': 'score-graph-svg',
        role: 'img'
      }, container);

      var defs = el('defs', {}, svg);
      // markerUnits=userSpaceOnUse : la flèche a une taille fixe, identique
      // quel que soit le tronçon (elle ne grossit plus avec l'épaisseur)
      var marker = el('marker', {
        id: 'scoreGraphArrow',
        viewBox: '0 0 10 10',
        refX: '9', refY: '5',
        markerWidth: String(ARROW), markerHeight: String(ARROW),
        orient: 'auto-start-reverse',
        markerUnits: 'userSpaceOnUse'
      }, defs);
      el('path', { d: 'M0,0 L10,5 L0,10 z', 'class': 'score-graph-arrow' }, marker);

      data.edges.forEach(function (e) {
        var p1 = state.pos[e.from];
        var p2 = state.pos[e.to];
        if (!p1 || !p2) return;
        var reverse = !!hasReverse[e.from + '→' + e.to];
        var seg = trimSegment(p1, p2);
        var path = edgePath(seg.a, seg.b, reverse);
        var title = e.label + ' — ' + (strings.best || 'best') + ' ' + e.best_fmt +
          ' · ' + (strings.median || 'médian') + ' ' + e.median_fmt +
          ' · ' + e.n + ' ' + (strings.runners || 'coureurs');
        var g = el('g', { 'class': 'score-graph-edge', tabindex: '0', role: 'link' }, svg);
        // Infos au survol uniquement (pas de libellé écrit sur l'arc :
        // les écritures se chevauchent et deviennent illisibles)
        el('title', {}, g).textContent = title;
        el('path', {
          d: path.d,
          'class': 'score-graph-edge-path',
          'stroke-width': EDGE_W,
          'marker-end': 'url(#scoreGraphArrow)'
        }, g);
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
        state.edgeEls[e.from + '→' + e.to] = g;
      });

      data.nodes.forEach(function (n) {
        var p = state.pos[n.id];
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
        state.nodeEls[String(n.id)] = g;
      });

      if (state.runnerId) drawPath(state.runnerId);
    }

    render();

    // Adaptation automatique à la largeur : re-rendu au redimensionnement.
    if (typeof ResizeObserver !== 'undefined') {
      var raf = 0;
      var ro = new ResizeObserver(function () {
        if (raf) cancelAnimationFrame(raf);
        raf = requestAnimationFrame(function () { raf = 0; render(); });
      });
      ro.observe(container);
    }

    // Sélecteur de coureur : affiche / efface le cheminement sur le graphe.
    var select = options.runnerSelectId ? document.getElementById(options.runnerSelectId) : null;
    if (select) {
      select.addEventListener('change', function () {
        state.runnerId = select.value || null;
        drawPath(state.runnerId);
      });
    }
  }

  var api = {
    computeDepths: computeDepths,
    computeLayout: computeLayout,
    edgePath: edgePath,
    trimSegment: trimSegment,
    EDGE_W: EDGE_W,
    runnerPathEdges: runnerPathEdges,
    findRunner: findRunner,
    init: init
  };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  global.ScoreGraph = api;
})(typeof window !== 'undefined' ? window : globalThis);
