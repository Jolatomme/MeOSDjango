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
  test('profondeur = plus long chemin depuis le départ', () => {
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

describe('ScoreGraph.edgeWidth', () => {
  test('épaisseur croissante avec le nombre de coureurs, bornée', () => {
    expect(ScoreGraph.edgeWidth(1)).toBeLessThan(ScoreGraph.edgeWidth(5));
    expect(ScoreGraph.edgeWidth(100)).toBe(ScoreGraph.edgeWidth(12));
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
});
