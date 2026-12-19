/**
 * Tests Jest du graphe des postes (course au score) — results/static/results/js/score-graph.js
 *
 * Couvre les fonctions pures exportées : profondeur des nœuds (plus long
 * chemin depuis le départ), disposition en colonnes déterministe, courbure
 * des arcs (deux sens = deux arcs incurvés distincts), épaisseur selon le
 * nombre de coureurs.
 */

const ScoreGraph = require('../static/results/js/score-graph.js');

const NODES = [
  { id: 'start', label: 'Départ', kind: 'start' },
  { id: 31, label: '31', kind: 'control' },
  { id: 32, label: '32', kind: 'control' },
  { id: 33, label: '33', kind: 'control' },
  { id: 'finish', label: 'Arrivée', kind: 'finish' },
];

// Fourche : deux branches 31→32 et 31→33
const EDGES = [
  { from: 'start', to: 31, n: 2 },
  { from: 31, to: 32, n: 1 },
  { from: 31, to: 33, n: 1 },
  { from: 32, to: 'finish', n: 1 },
  { from: 33, to: 'finish', n: 1 },
];

describe('ScoreGraph.computeDepths', () => {
  test('profondeur = nombre minimal de tronçons depuis le départ (BFS)', () => {
    const depth = ScoreGraph.computeDepths(NODES, EDGES);
    expect(depth['start']).toBe(0);
    expect(depth[31]).toBe(1);
    expect(depth[32]).toBe(2);
    expect(depth[33]).toBe(2);
    expect(depth['finish']).toBe(3);
  });

  test('nœud isolé retombe à 0', () => {
    const depth = ScoreGraph.computeDepths(
      [{ id: 'start' }, { id: 99 }], [{ from: 'start', to: 'start', n: 1 }]
    );
    expect(depth[99]).toBe(0);
  });

  test('graphe cyclique (aller-retour entre deux postes) : profondeurs bornées', () => {
    // En course au score un coureur peut faire 31→32 puis 32→31 : le graphe
    // contient un cycle et le « plus long chemin » n'existe pas. Le BFS
    // donne des profondeurs stables et faibles.
    const nodes = [{ id: 'start' }, { id: 31 }, { id: 32 }, { id: 33 }, { id: 'finish' }];
    const edges = [
      { from: 'start', to: 31 },
      { from: 31, to: 32 },
      { from: 32, to: 31 },   // retour en arrière
      { from: 32, to: 33 },
      { from: 33, to: 'finish' },
    ];
    const depth = ScoreGraph.computeDepths(nodes, edges);
    expect(depth['start']).toBe(0);
    expect(depth[31]).toBe(1);
    expect(depth[32]).toBe(2);
    expect(depth[33]).toBe(3);
    expect(depth['finish']).toBe(4);
    // borné : jamais de divergence malgré le cycle
    expect(Math.max(...Object.values(depth))).toBeLessThanOrEqual(nodes.length);
  });
});

describe('ScoreGraph.computeLayout', () => {
  test('disposition déterministe en colonnes', () => {
    const l1 = ScoreGraph.computeLayout(NODES, EDGES);
    const l2 = ScoreGraph.computeLayout(NODES, EDGES);
    expect(l1.positions).toEqual(l2.positions);
    // colonne = profondeur : start à gauche, finish à droite
    expect(l1.positions['start'].x).toBeLessThan(l1.positions[31].x);
    expect(l1.positions[31].x).toBeLessThan(l1.positions[32].x);
    expect(l1.positions[32].x).toBeLessThan(l1.positions['finish'].x);
    // les deux branches sont sur des lignes distinctes
    expect(l1.positions[32].y).not.toBe(l1.positions[33].y);
    expect(l1.width).toBeGreaterThan(0);
    expect(l1.height).toBeGreaterThan(0);
  });

  test('sans largeur cible : largeur par défaut (COL_W fixe)', () => {
    const l = ScoreGraph.computeLayout(NODES, EDGES);
    // maxDepth = 3 → largeur = 2*50 + 3*180 + 2*24
    expect(l.width).toBeCloseTo(688, 5);
  });

  test('avec largeur cible : le graphe s\'étire exactement sur cette largeur', () => {
    const l = ScoreGraph.computeLayout(NODES, EDGES, { width: 2000 });
    expect(l.width).toBeCloseTo(2000, 5);
    // les colonnes sont plus espacées qu'en largeur par défaut
    const def = ScoreGraph.computeLayout(NODES, EDGES);
    expect(l.positions[31].x - l.positions['start'].x)
      .toBeGreaterThan(def.positions[31].x - def.positions['start'].x);
  });

  test('largeur cible trop étroite : largeur de colonne bornée à MIN_COL_W', () => {
    const l = ScoreGraph.computeLayout(NODES, EDGES, { width: 300 });
    // colonne = 110 (MIN_COL_W) → largeur = 2*50 + 3*110 + 2*24 = 478 > 300
    expect(l.width).toBeCloseTo(478, 5);
    expect(l.positions[31].x - l.positions['start'].x).toBeCloseTo(110, 5);
  });

  test('répartition homogène : les colonnes occupées sont espacées uniformément', () => {
    const l = ScoreGraph.computeLayout(NODES, EDGES, { width: 2000 });
    // 4 colonnes occupées (profondeurs 0,1,2,3) → écart constant entre colonnes
    const xs = ['start', 31, 32, 'finish'].map(id => l.positions[id].x);
    const gaps = [xs[1] - xs[0], xs[2] - xs[1], xs[3] - xs[2]];
    expect(gaps[0]).toBeCloseTo(gaps[1], 5);
    expect(gaps[1]).toBeCloseTo(gaps[2], 5);
    expect(gaps[0]).toBeCloseTo((2000 - 148) / 3, 5);
  });

  test('graphe cyclique : pas de colonne vide au milieu', () => {
    // aller-retour 31↔32 : avec un « plus long chemin » les profondeurs
    // divergeraient et les postes s'agglutineraient aux extrémités
    const nodes = [{ id: 'start' }, { id: 31 }, { id: 32 }, { id: 33 }, { id: 'finish' }];
    const edges = [
      { from: 'start', to: 31 }, { from: 31, to: 32 }, { from: 32, to: 31 },
      { from: 32, to: 33 }, { from: 33, to: 'finish' },
    ];
    const l = ScoreGraph.computeLayout(nodes, edges, { width: 1600 });
    const xs = Object.values(l.positions).map(p => p.x).sort((a, b) => a - b);
    const distinct = [...new Set(xs)];
    // 5 colonnes occupées, aucun grand trou au milieu
    expect(distinct.length).toBe(5);
    const gaps = distinct.slice(1).map((x, i) => x - distinct[i]);
    gaps.forEach(g => expect(g).toBeCloseTo((1600 - 148) / 4, 3));
  });
});

describe('ScoreGraph.runnerPathEdges / findRunner', () => {
  test('paires d\'arcs successives d\'un chemin', () => {
    expect(ScoreGraph.runnerPathEdges(['start', 31, 32, 'finish'])).toEqual([
      { from: 'start', to: 31 },
      { from: 31, to: 32 },
      { from: 32, to: 'finish' },
    ]);
    expect(ScoreGraph.runnerPathEdges([])).toEqual([]);
    expect(ScoreGraph.runnerPathEdges(['start'])).toEqual([]);
  });

  test('findRunner compare les id en chaîne (select → string)', () => {
    const runners = [{ id: 1, name: 'C1' }, { id: 22, name: 'C22' }];
    expect(ScoreGraph.findRunner(runners, '22').name).toBe('C22');
    expect(ScoreGraph.findRunner(runners, 1).name).toBe('C1');
    expect(ScoreGraph.findRunner(runners, '99')).toBeNull();
  });
});

describe('ScoreGraph.edgePath', () => {
  test('arc avec sens inverse plus incurvé que sans', () => {
    const p1 = { x: 0, y: 0 };
    const p2 = { x: 100, y: 0 };
    const plain = ScoreGraph.edgePath(p1, p2, false);
    const rev = ScoreGraph.edgePath(p1, p2, true);
    expect(plain.d).toMatch(/^M0 0 Q-?\d/);
    expect(rev.d).toContain('Q');
    // courbures opposées / différentes selon le sens
    expect(rev.cy).not.toBe(plain.cy);
  });

  test('arc vertical : décalage horizontal', () => {
    const p = ScoreGraph.edgePath({ x: 0, y: 0 }, { x: 0, y: 100 }, false);
    expect(p.cx).not.toBe(0);
    expect(p.cy).toBe(50);
  });
});

describe('ScoreGraph.trimSegment', () => {
  test('rogne le segment aux bordures des nœuds', () => {
    const seg = ScoreGraph.trimSegment({ x: 0, y: 0 }, { x: 200, y: 0 });
    expect(seg.a.x).toBeCloseTo(24, 5);                    // NODE_R après le départ
    expect(seg.b.x).toBeCloseTo(200 - 24 - 9, 5);          // NODE_R + flèche avant l'arrivée
    expect(seg.a.y).toBe(0);
    expect(seg.b.y).toBe(0);
  });
});

describe('ScoreGraph.init (rendu SVG en jsdom)', () => {
  test('rend nœuds et arcs cliquables', () => {
    document.body.innerHTML = '<div id="g"></div>';
    const edges = EDGES.map(e => ({ ...e, key: `${e.from}__${e.to}`, label: 'L', best_fmt: '1:00', median_fmt: '1:10' }));
    let clicked = null;
    ScoreGraph.init({
      containerId: 'g',
      data: { nodes: NODES, edges },
      heatmapUrl: '/heatmap/',
      strings: { runners: 'coureurs', best: 'best', median: 'médian' },
    });
    expect(document.querySelectorAll('.score-graph-node').length).toBe(5);
    expect(document.querySelectorAll('.score-graph-edge').length).toBe(5);
    // pas de libellé écrit sur les arcs (illisible quand ils se chevauchent),
    // mais l'info reste dans le <title> (survol)
    expect(document.querySelectorAll('.score-graph-edge-label').length).toBe(0);
    expect(document.querySelector('.score-graph-edge title').textContent).toContain('1:00');
    // tous les arcs ont la même épaisseur, quelle que soit leur fréquentation
    const widths = [...document.querySelectorAll('.score-graph-edge-path')]
      .map(p => p.getAttribute('stroke-width'));
    expect(new Set(widths).size).toBe(1);
    expect(widths[0]).toBe(String(ScoreGraph.EDGE_W));
    // flèche de taille fixe (userSpaceOnUse) : elle ne grossit pas avec le trait
    const marker = document.querySelector('#scoreGraphArrow');
    expect(marker.getAttribute('markerUnits')).toBe('userSpaceOnUse');
    // les arcs sont rognés au bord des nœuds (pas sous les cercles)
    const firstEdge = document.querySelector('.score-graph-edge-path');
    expect(firstEdge.getAttribute('d')).toMatch(/^M\d/);
    // clic sur un arc → heatmap filtrée sur ce déroulé
    const original = window.location.href;
    delete window.location;
    window.location = { href: original };
    const edge = document.querySelectorAll('.score-graph-edge')[0];
    edge.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
    expect(window.location.href).toBe('/heatmap/?leg=' + encodeURIComponent(edges[0].key));
  });

  test('sans conteneur ou sans données : ne plante pas', () => {
    expect(() => ScoreGraph.init({ containerId: 'absent', data: null })).not.toThrow();
  });

  test('sélecteur de coureur : trace puis efface le cheminement', () => {
    document.body.innerHTML =
      '<select id="sel"><option value="">-</option><option value="1">C1</option><option value="2">C2</option></select>' +
      '<div id="g"></div>';
    const edges = EDGES.map(e => ({ ...e, key: `${e.from}__${e.to}`, label: 'L', best_fmt: '1:00', median_fmt: '1:10' }));
    const runners = [
      { id: 1, name: 'Coureur 1', path: ['start', 31, 32, 'finish'] },
      { id: 2, name: 'Coureur 2', path: ['start', 31, 33, 'finish'] },
    ];
    ScoreGraph.init({
      containerId: 'g',
      data: { nodes: NODES, edges },
      runners,
      runnerSelectId: 'sel',
      heatmapUrl: '/heatmap/',
      strings: { runners: 'coureurs', best: 'best', median: 'médian', runnerPath: 'Chemin' },
    });
    const sel = document.getElementById('sel');
    // aucun coureur : pas de surbrillance
    expect(document.querySelectorAll('.on-path').length).toBe(0);
    // sélection de C1 → seuls les 3 arcs empruntés + 4 nœuds passent en rouge
    // (pas de polyligne superposée)
    sel.value = '1';
    sel.dispatchEvent(new window.Event('change', { bubbles: true }));
    expect(document.querySelectorAll('.score-graph-path').length).toBe(0);
    expect(document.querySelectorAll('.score-graph-edge.on-path').length).toBe(3);
    expect(document.querySelectorAll('.score-graph-node.on-path').length).toBe(4);
    expect(document.querySelector('.score-graph-svg').classList.contains('has-path')).toBe(true);
    // l'arc start→31 est partagé : surligné aussi bien pour C1 que C2
    sel.value = '2';
    sel.dispatchEvent(new window.Event('change', { bubbles: true }));
    expect(document.querySelectorAll('.score-graph-edge.on-path').length).toBe(3);
    // retour à « Aucun » : la surbrillance est effacée
    sel.value = '';
    sel.dispatchEvent(new window.Event('change', { bubbles: true }));
    expect(document.querySelectorAll('.score-graph-path').length).toBe(0);
    expect(document.querySelectorAll('.on-path').length).toBe(0);
    expect(document.querySelector('.score-graph-svg').classList.contains('has-path')).toBe(false);
  });

  test('coureur sans chemin (abandon sans pointage) : rien à tracer', () => {
    document.body.innerHTML =
      '<select id="sel"><option value="">-</option><option value="3">C3</option></select>' +
      '<div id="g"></div>';
    const edges = EDGES.map(e => ({ ...e, key: `${e.from}__${e.to}`, label: 'L', best_fmt: '1:00', median_fmt: '1:10' }));
    ScoreGraph.init({
      containerId: 'g',
      data: { nodes: NODES, edges },
      runners: [{ id: 3, name: 'Coureur 3', path: [] }],
      runnerSelectId: 'sel',
      heatmapUrl: '/heatmap/',
      strings: {},
    });
    const sel = document.getElementById('sel');
    sel.value = '3';
    sel.dispatchEvent(new window.Event('change', { bubbles: true }));
    expect(document.querySelectorAll('.on-path').length).toBe(0);
  });
});
