"""
Tests unitaires pour mop_receiver.py.

Couvre les corrections issues de l'analyse du protocole MOP :
  1. Namespace xmlns="http://www.melin.nu/mop" géré par _strip_ns()
  2. Radio de <cls> est un attribut, pas un élément enfant
  3. Suppression <cls> nettoie aussi mopClassControl
  4. Suppression <cmp> nettoie aussi mopRadio
  5. Suppression <tm> nettoie aussi mopTeamMember
"""

from unittest.mock import patch, MagicMock, call
from xml.etree import ElementTree as ET
import pytest

from results.mop_receiver import (
    process_mop_xml, process_competitor, process_team,
    process_class, process_organization, process_control,
    process_competition, _update_link_table, mop_response,
    _strip_ns, _parse_id, MOP_NS,
)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def xml_bytes(content: str) -> bytes:
    """Enveloppe dans un MOPDiff avec namespace."""
    return (
        f'<MOPDiff xmlns="{MOP_NS}">{content}</MOPDiff>'
    ).encode()


def xml_bytes_no_ns(content: str) -> bytes:
    """MOPDiff sans namespace (MeOS ancien)."""
    return f'<MOPDiff>{content}</MOPDiff>'.encode()


def elem(tag, attribs=None, text=None, children=None):
    el = ET.Element(tag, attrib=attribs or {})
    if text:
        el.text = text
    for ctag, cattribs, ctext in (children or []):
        c = ET.SubElement(el, ctag, attrib=cattribs or {})
        if ctext:
            c.text = ctext
    return el


def ns_elem(tag, attribs=None, text=None, children=None):
    """Élément avec namespace MeOS (comme ElementTree le retourne après parsing)."""
    full_tag = f'{{{MOP_NS}}}{tag}'
    el = ET.Element(full_tag, attrib=attribs or {})
    if text:
        el.text = text
    for ctag, cattribs, ctext in (children or []):
        c = ET.SubElement(el, f'{{{MOP_NS}}}{ctag}', attrib=cattribs or {})
        if ctext:
            c.text = ctext
    return el


# ─── Tests _strip_ns ──────────────────────────────────────────────────────────

class TestStripNs:
    def test_avec_namespace(self):
        assert _strip_ns(f'{{{MOP_NS}}}MOPComplete') == 'MOPComplete'

    def test_sans_namespace(self):
        assert _strip_ns('MOPComplete') == 'MOPComplete'

    def test_tag_enfant(self):
        assert _strip_ns(f'{{{MOP_NS}}}cmp') == 'cmp'


# ─── Tests mop_response ───────────────────────────────────────────────────────

class TestMopResponse:
    def test_ok(self):
        assert 'status="OK"' in mop_response('OK')

    def test_badpwd(self):
        assert 'status="BADPWD"' in mop_response('BADPWD')

    def test_xml_declaration(self):
        assert mop_response('OK').startswith('<?xml')


# ─── Tests process_mop_xml — namespace ───────────────────────────────────────

class TestProcessMopXmlNamespace:
    """Vérifie que le namespace MeOS est correctement géré."""

    @pytest.fixture(autouse=True)
    def _not_frozen(self):
        with patch('results.mop_receiver._competition_is_frozen', return_value=False), \
             patch('results.mop_receiver._get_preserved_competition_fields', return_value={}):
            yield

    @patch('results.mop_receiver.transaction')
    @patch('results.mop_receiver.clear_competition')
    def test_namespace_mop_complete(self, mock_clear, mock_tx):
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)

        xml = f'<MOPComplete xmlns="{MOP_NS}"></MOPComplete>'.encode()
        status = process_mop_xml(1, xml)

        assert status == 'OK'
        mock_clear.assert_called_once_with(1)

    @patch('results.mop_receiver.transaction')
    @patch('results.mop_receiver.clear_competition')
    def test_namespace_mop_diff(self, mock_clear, mock_tx):
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)

        xml = f'<MOPDiff xmlns="{MOP_NS}"></MOPDiff>'.encode()
        status = process_mop_xml(1, xml)

        assert status == 'OK'
        mock_clear.assert_not_called()

    @patch('results.mop_receiver.transaction')
    @patch('results.mop_receiver.clear_competition')
    def test_sans_namespace(self, mock_clear, mock_tx):
        """MeOS ancien sans namespace — doit aussi fonctionner."""
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)

        xml = b'<MOPComplete></MOPComplete>'
        status = process_mop_xml(1, xml)
        assert status == 'OK'

    def test_xml_invalide(self):
        assert process_mop_xml(1, b'pas du xml') == 'BADXML'

    def test_racine_inconnue(self):
        assert process_mop_xml(1, b'<AutreTag></AutreTag>') == 'BADXML'

    @patch('results.mop_receiver.transaction')
    @patch('results.mop_receiver.clear_competition')
    def test_dispatch_avec_namespace(self, mock_clear, mock_tx):
        """Les enfants avec namespace sont bien dispatchés.
        
        PROCESSORS est construit à l'import avec des références directes :
        patcher le nom du module ne suffit pas, il faut patcher le dict.
        """
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)

        mock_cmp = MagicMock()
        xml = (
            f'<MOPComplete xmlns="{MOP_NS}">'
            '<cmp id="1"><base org="1" cls="2" stat="1" '
            'st="0" rt="6000">Alice</base></cmp>'
            '</MOPComplete>'
        ).encode()

        with patch.dict('results.mop_receiver.PROCESSORS', {'cmp': mock_cmp}):
            status = process_mop_xml(1, xml)

        assert status == 'OK'
        mock_cmp.assert_called_once()

    @patch('results.mop_receiver.transaction')
    @patch('results.mop_receiver.clear_competition')
    def test_exemple_complet_du_protocole(self, mock_clear, mock_tx):
        """Teste l'exemple exact donné dans le document MOP.
        
        Utilise patch.dict sur PROCESSORS pour intercepter les appels,
        car le dict contient des références directes aux fonctions.
        """
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)

        xml = f'''<MOPComplete xmlns="{MOP_NS}">
          <competition date="2012-08-12" organizer="OK Linné"
                       homepage="http://www.oklinne.nu"
                       zerotime="09:00:00">Linnéklassikern</competition>
          <ctrl id="70">Radio</ctrl>
          <cls id="1" ord="10" radio="70">H21E</cls>
          <cls id="19" ord="190" radio="">H35</cls>
          <org id="255" nat="SWE">Länna IF</org>
          <org id="515" nat="SWE">OK Österåker</org>
          <cmp id="5490" card="12345">
            <base org="515" cls="1" stat="1" st="370800"
                  rt="71480" bib="100" nat="SWE">Jonas Svensson</base>
            <radio>70,27160</radio>
          </cmp>
        </MOPComplete>'''.encode()

        mc    = MagicMock()
        mctrl = MagicMock()
        mcls  = MagicMock()
        morg  = MagicMock()
        mcmp  = MagicMock()

        with patch.dict('results.mop_receiver.PROCESSORS', {
            'competition': mc,
            'ctrl':        mctrl,
            'cls':         mcls,
            'org':         morg,
            'cmp':         mcmp,
        }):
            status = process_mop_xml(1, xml)

        assert status == 'OK'
        mc.assert_called_once()
        mctrl.assert_called_once()
        assert mcls.call_count == 2
        assert morg.call_count == 2
        mcmp.assert_called_once()


# ─── Tests process_class — BUG CORRIGÉ : radio est un attribut ───────────────

class TestProcessClass:
    """
    CORRECTION PRINCIPALE : dans le protocole MOP, les radio controls
    sont dans l'attribut radio="..." de <cls>, pas dans un élément enfant.
    Exemple : <cls id="1" ord="10" radio="70">H21E</cls>
    """

    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_radio_attribut_simple(self, mock_upsert, mock_link):
        """<cls radio="70"> — un seul contrôle, attribut."""
        el = elem('cls', {'id': '1', 'ord': '10', 'radio': '70'}, text='H21E')
        process_class(1, el)

        mock_upsert.assert_called_once()
        mock_link.assert_called_once_with('mopClassControl', 1, 1, 'ctrl', '70')

    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_radio_attribut_multi_leg(self, mock_upsert, mock_link):
        """<cls radio="31,32;33"> — 2 legs, attribut."""
        el = elem('cls', {'id': '2', 'ord': '20', 'radio': '31,32;33'}, text='Relais')
        process_class(1, el)
        mock_link.assert_called_once_with('mopClassControl', 1, 2, 'ctrl', '31,32;33')

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_radio_vide_supprime_anciens_controles(self, mock_upsert, mock_conn):
        """<cls radio=""> — pas de radio, supprimer les anciens contrôles."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cls', {'id': '19', 'ord': '190', 'radio': ''}, text='H35')
        process_class(1, el)

        sql = cur.execute.call_args[0][0]
        assert 'DELETE' in sql
        assert 'ClassControl' in sql

    @patch('results.mop_receiver.connection')
    def test_delete_nettoie_classcontrol(self, mock_conn):
        """Suppression d'une classe doit aussi supprimer mopClassControl."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cls', {'id': '1', 'delete': 'true'})
        process_class(1, el)

        deleted_tables = [c[0][0] for c in cur.execute.call_args_list]
        assert any('ClassControl' in s for s in deleted_tables)
        assert any('mopClass' in s and 'Control' not in s for s in deleted_tables)

    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_radio_attribut_avec_namespace(self, mock_upsert, mock_link):
        """Fonctionne aussi avec les éléments portant le namespace MeOS."""
        el = ns_elem('cls', {'id': '1', 'ord': '10', 'radio': '70'}, text='H21E')
        process_class(1, el)
        mock_link.assert_called_once_with('mopClassControl', 1, 1, 'ctrl', '70')


# ─── Tests process_competitor ─────────────────────────────────────────────────

class TestProcessCompetitor:

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_insertion_normale(self, mock_upsert, mock_conn):
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490', 'card': '12345'}, children=[
            ('base', {'org': '515', 'cls': '1', 'stat': '1',
                      'st': '370800', 'rt': '71480'}, 'Jonas Svensson'),
        ])
        process_competitor(1, el)

        _, called_cid, called_id, fields = mock_upsert.call_args[0]
        assert called_id == 5490
        assert fields['name'] == 'Jonas Svensson'
        assert fields['rt']   == 71480

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_attribut_card_stocke(self, mock_upsert, mock_conn):
        """<cmp card="12345"> → le numéro de puce est enregistré."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490', 'card': '12345'}, children=[
            ('base', {'org': '515', 'cls': '1', 'stat': '1',
                      'st': '370800', 'rt': '71480'}, 'Jonas Svensson'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['card'] == '12345'

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_sans_attribut_card_ne_lecrase_pas(self, mock_upsert, mock_conn):
        """MOPDiff partiel sans card → pas de champ card (pas d'écrasement)."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'Alice'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert 'card' not in fields

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_attribut_bib_stocke(self, mock_upsert, mock_conn):
        """<base bib="218"> → le dossard est enregistré."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490'}, children=[
            ('base', {'org': '515', 'cls': '1', 'stat': '1',
                      'st': '370800', 'rt': '71480', 'bib': '218'},
             'Jonas Svensson'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['bib'] == '218'

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_sans_attribut_bib_ne_lecrase_pas(self, mock_upsert, mock_conn):
        """MOPDiff partiel sans bib → pas de champ bib (pas d'écrasement)."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'Alice'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert 'bib' not in fields

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_card_zero_efface_le_numero(self, mock_upsert, mock_conn):
        """<cmp card="0"> → le numéro de puce doit être retiré ('')."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490', 'card': '0'}, children=[
            ('base', {'org': '515', 'cls': '1', 'stat': '1',
                      'st': '370800', 'rt': '71480'}, 'Jonas Svensson'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['card'] == ''

    # ── Nationalité (attribut nat sur <base>) ────────────────────────────────

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_attribut_nat_stocke(self, mock_upsert, mock_conn):
        """<base nat="SWE"> → la nationalité est enregistrée (majorée)."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490'}, children=[
            ('base', {'org': '515', 'cls': '1', 'stat': '1',
                      'st': '370800', 'rt': '71480', 'nat': ' swe '},
             'Jonas Svensson'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['nat'] == 'SWE'

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_sans_attribut_nat_ne_lecrase_pas(self, mock_upsert, mock_conn):
        """MOPDiff partiel sans nat → pas de champ nat (pas d'écrasement)."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '5',
                      'st': '0', 'rt': '0'}, 'Alice'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert 'nat' not in fields

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_radio_parse(self, mock_upsert, mock_conn):
        """<radio>70,27160</radio> → (cid, id, 70, 27160)"""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'Alice'),
            ('radio', {}, '70,27160'),
        ])
        process_competitor(1, el)

        rows = cur.executemany.call_args[0][1]
        assert (1, 1, 70, 27160) in rows

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_radio_multiple(self, mock_upsert, mock_conn):
        """<radio>31,1200;32,2500</radio> → deux lignes."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '5000'}, 'Bob'),
            ('radio', {}, '31,1200;32,2500'),
        ])
        process_competitor(1, el)
        rows = cur.executemany.call_args[0][1]
        assert (1, 1, 31, 1200) in rows
        assert (1, 1, 32, 2500) in rows

    @patch('results.mop_receiver.connection')
    def test_delete_nettoie_radio(self, mock_conn):
        """Suppression d'un compétiteur doit aussi supprimer mopRadio."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490', 'delete': 'true'})
        process_competitor(1, el)

        deleted = [c[0][0] for c in cur.execute.call_args_list]
        assert any('mopCompetitor' in s for s in deleted)
        assert any('mopRadio' in s for s in deleted)

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_avec_namespace(self, mock_upsert, mock_conn):
        """Fonctionne avec des éléments portant le namespace."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = ns_elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '5000'}, 'Carla'),
        ])
        process_competitor(1, el)
        mock_upsert.assert_called_once()


# ─── Tests process_team ───────────────────────────────────────────────────────

class TestProcessTeam:

    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_insertion(self, mock_upsert, mock_link):
        el = elem('tm', {'id': '100'}, children=[
            ('base', {'org': '3', 'cls': '10', 'stat': '1',
                      'st': '0', 'rt': '12000'}, 'Equipe A'),
            ('r', {}, '101,102;103'),
        ])
        process_team(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Equipe A'
        mock_link.assert_called_once_with('mopTeamMember', 1, 100, 'rid', '101,102;103')

    @patch('results.mop_receiver.connection')
    def test_delete_nettoie_membres(self, mock_conn):
        """Suppression d'une équipe doit aussi supprimer mopTeamMember."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('tm', {'id': '100', 'delete': 'true'})
        process_team(1, el)

        deleted = [c[0][0] for c in cur.execute.call_args_list]
        assert any('mopTeam' in s and 'Member' not in s for s in deleted)
        assert any('mopTeamMember' in s for s in deleted)


# ─── Tests _update_link_table ─────────────────────────────────────────────────

class TestUpdateLinkTable:

    @patch('results.mop_receiver.connection')
    def test_radio_simple(self, mock_conn):
        """'70' → leg=1 ord=0 value=70"""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 1, 'ctrl', '70')
        rows = cur.executemany.call_args[0][1]
        assert (1, 1, 1, 0, 70) in rows
        assert len(rows) == 1

    @patch('results.mop_receiver.connection')
    def test_deux_fractions(self, mock_conn):
        """'31,32;33' → 3 lignes sur 2 legs."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 10, 'ctrl', '31,32;33')
        rows = cur.executemany.call_args[0][1]
        assert (1, 10, 1, 0, 31) in rows
        assert (1, 10, 1, 1, 32) in rows
        assert (1, 10, 2, 0, 33) in rows

    @patch('results.mop_receiver.connection')
    def test_encoded_vide(self, mock_conn):
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 10, 'ctrl', '')
        cur.executemany.assert_not_called()

    @patch('results.mop_receiver.connection')
    def test_supprime_avant_inserer(self, mock_conn):
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 10, 'ctrl', '70')
        assert 'DELETE' in cur.execute.call_args_list[0][0][0]


# ─── Tests _parse_id ──────────────────────────────────────────────────────────

class TestParseId:
    """Vérifie l'extraction du numéro entier en tête d'identifiant MeOS."""

    def _call(self, s):
        return _parse_id(s)

    def test_numero_simple(self):
        assert self._call('70') == 70

    def test_suffixe_tiret_un(self):
        """Cas principal signalé : "31-1" → 31."""
        assert self._call('31-1') == 31

    def test_suffixe_tiret_autre(self):
        assert self._call('32-99') == 32

    def test_suffixe_non_numerique(self):
        assert self._call('100abc') == 100

    def test_espaces_ignores(self):
        assert self._call('  42 ') == 42

    def test_espaces_avec_suffixe(self):
        assert self._call(' 31-1 ') == 31

    def test_chaine_vide_leve_valuerror(self):
        with pytest.raises(ValueError):
            self._call('')

    def test_chaine_sans_chiffre_leve_valuerror(self):
        with pytest.raises(ValueError):
            self._call('abc')

    def test_signe_negatif_conserve(self):
        """Un identifiant négatif initial est conservé (boîtier d'arrivée
        radio hors plage positive)."""
        assert self._call('-1') == -1
        assert self._call(' -77 ') == -77

    def test_grand_numero(self):
        assert self._call('12345-1') == 12345


# ─── Tests _update_link_table — suffixes parasites ────────────────────────────

class TestUpdateLinkTableParseId:
    """Vérifie que _update_link_table tolère les identifiants avec suffixes."""

    @patch('results.mop_receiver.connection')
    def test_suffixe_tiret_dans_radio_simple(self, mock_conn):
        """'31-1' → valeur stockée = 31."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 10, 'ctrl', '31-1')
        rows = cur.executemany.call_args[0][1]
        assert (1, 10, 1, 0, 31) in rows

    @patch('results.mop_receiver.connection')
    def test_suffixe_tiret_dans_multi_controles(self, mock_conn):
        """'31-1,32-1;33-1' → valeurs 31, 32, 33."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 10, 'ctrl', '31-1,32-1;33-1')
        rows = cur.executemany.call_args[0][1]
        assert (1, 10, 1, 0, 31) in rows
        assert (1, 10, 1, 1, 32) in rows
        assert (1, 10, 2, 0, 33) in rows

    @patch('results.mop_receiver.connection')
    def test_mix_suffixe_et_normal(self, mock_conn):
        """'31-1,32' → valeurs 31 et 32 (mix correct/suffixé)."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        _update_link_table('mopClassControl', 1, 10, 'ctrl', '31-1,32')
        rows = cur.executemany.call_args[0][1]
        assert (1, 10, 1, 0, 31) in rows
        assert (1, 10, 1, 1, 32) in rows


# ─── Tests process_competitor — suffixes dans les postes radio ────────────────

class TestProcessCompetitorParseId:
    """Vérifie que process_competitor tolère les numéros de poste avec suffixes."""

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_radio_avec_suffixe_tiret(self, mock_upsert, mock_conn):
        """<radio>31-1,1200</radio> → ctrl=31, rt=1200."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '5000'}, 'Alice'),
            ('radio', {}, '31-1,1200'),
        ])
        process_competitor(1, el)

        rows = cur.executemany.call_args[0][1]
        assert (1, 1, 31, 1200) in rows

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_radio_multiple_avec_suffixes(self, mock_upsert, mock_conn):
        """<radio>31-1,1200;32-1,2500</radio> → deux lignes avec ctrl 31 et 32."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '5000'}, 'Bob'),
            ('radio', {}, '31-1,1200;32-1,2500'),
        ])
        process_competitor(1, el)

        rows = cur.executemany.call_args[0][1]
        assert (1, 1, 31, 1200) in rows
        assert (1, 1, 32, 2500) in rows

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_radio_sans_suffixe_inchange(self, mock_upsert, mock_conn):
        """Les postes sans suffixe continuent de fonctionner normalement."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'Carla'),
            ('radio', {}, '70,27160'),
        ])
        process_competitor(1, el)

        rows = cur.executemany.call_args[0][1]
        assert (1, 1, 70, 27160) in rows


# ─── Couverture complémentaire (clear_competition, _upsert, frozen, …) ──────

class TestClearCompetition:

    @patch('results.mop_receiver.connection')
    def test_supprime_toutes_les_tables(self, mock_conn):
        from results.mop_receiver import clear_competition, MEOS_TABLES
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        clear_competition(7)

        assert cur.execute.call_count >= len(MEOS_TABLES)
        for c in cur.execute.call_args_list:
            assert 'DELETE' in c.args[0]
            assert c.args[1] == [7]


class TestUpsert:

    def _run(self, exists):
        from results.mop_receiver import _upsert
        cur = MagicMock()
        cur.fetchone.return_value = exists
        with patch('results.mop_receiver.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            _upsert('mopCompetition', 1, 99, {'name': 'Test', 'date': '2026-01-01'})
            return cur.execute.call_args_list

    def test_update_si_existe(self):
        calls = self._run((1,))
        assert 'UPDATE' in calls[1][0][0]
        assert calls[1][0][1] == ['Test', '2026-01-01', 1, 99]

    def test_insert_si_absent(self):
        calls = self._run(None)
        assert 'INSERT' in calls[1][0][0]
        assert calls[1][0][1] == [1, 99, 'Test', '2026-01-01']


class TestProcessCompetition:

    @patch('results.mop_receiver._upsert')
    def test_champs_complets(self, mock_upsert):
        from results.mop_receiver import process_competition
        el = elem('competition',
                  {'date': '2026-01-01', 'organizer': 'OK Linné',
                   'homepage': 'http://x', 'zerotime': '09:00:00'},
                  text='Course Test')
        process_competition(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Course Test'
        assert fields['date'] == '2026-01-01'
        assert fields['organizer'] == 'OK Linné'
        assert fields['homepage'] == 'http://x'

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_organizer_vide_nefface_pas_la_valeur_site(self, mock_conn, mock_upsert):
        """MOPDiff avec organizer vide : un organisateur renseigné côté site
        (admin/gestion) survit — l'import ne fournit rien, il n'efface pas."""
        from results.mop_receiver import process_competition
        cur = MagicMock()
        cur.fetchone.return_value = ('Echo 73',)
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('competition', {'date': '2026-01-01'}, text='Course Test')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert 'organizer' not in fields
        assert 'SELECT organizer' in cur.execute.call_args[0][0]

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_organizer_vide_sans_ligne_ecrit_vide(self, mock_conn, mock_upsert):
        """Première insertion (ligne absente) : organizer vide est écrit."""
        from results.mop_receiver import process_competition
        cur = MagicMock()
        cur.fetchone.return_value = None
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('competition', {'date': '2026-01-01'}, text='Course Test')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['organizer'] == ''

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_organizer_vide_valeur_site_vide_ecrit_vide(self, mock_conn, mock_upsert):
        """Valeur conservée déjà vide : l'import écrit vide (rien à préserver)."""
        from results.mop_receiver import process_competition
        cur = MagicMock()
        cur.fetchone.return_value = ('',)
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('competition', {'date': '2026-01-01'}, text='Course Test')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['organizer'] == ''

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_organizer_explicite_ne_lit_pas_la_base(self, mock_conn, mock_upsert):
        """Organizer fourni par l'import (MeOS/IOF) : valeur explicite
        prioritaire, aucune lecture de la valeur conservée."""
        from results.mop_receiver import process_competition
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('competition', {'date': '2026-01-01', 'organizer': 'OK Melin'},
                  text='Course Test')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['organizer'] == 'OK Melin'
        mock_conn.cursor.assert_not_called()


# ─── Préservation de mopCompetition.organizer/.livelox/.logo sur MOPComplete ───

class TestPreserveLivelox:
    """organizer/livelox/logo sont gérés côté site (admin, formulaire de
    gestion) : MeOS efface mopCompetition à chaque MOPComplete — les valeurs
    doivent survivre (PRESERVED_COMPETITION_FIELDS), sans jamais effacer une
    valeur explicite envoyée par l'import."""

    def _run(self, root, get_returns=None, calls=None):
        """Exécute process_mop_xml avec clear + champs préservés mockés."""
        calls = calls if calls is not None else []
        with patch('results.mop_receiver._competition_is_frozen', return_value=False), \
             patch('results.mop_receiver.transaction') as mock_tx, \
             patch('results.mop_receiver.clear_competition') as mock_clear, \
             patch('results.mop_receiver._get_preserved_competition_fields') as mock_get, \
             patch('results.mop_receiver._restore_preserved_competition_fields') as mock_restore:
            mock_tx.atomic.return_value.__enter__ = lambda s: s
            mock_tx.atomic.return_value.__exit__ = MagicMock(return_value=False)
            mock_get.side_effect = (
                lambda cid: calls.append(('get', cid)) or (get_returns or {})
            )
            mock_clear.side_effect = lambda cid: calls.append(('clear', cid))
            mock_restore.side_effect = (
                lambda cid, fields: calls.append(('restore', cid, fields))
            )
            status = process_mop_xml(1, root)
        return status, calls

    def test_mop_complete_lit_avant_clear_puis_restaure(self):
        xml = f'<MOPComplete xmlns="{MOP_NS}"></MOPComplete>'.encode()
        status, calls = self._run(
            xml, get_returns={
                'livelox': 'https://livelox.example/42',
                'logo': 'logo-abc123def456.png',
            },
        )
        assert status == 'OK'
        assert calls == [
            ('get', 1),
            ('clear', 1),
            ('restore', 1, {
                'livelox': 'https://livelox.example/42',
                'logo': 'logo-abc123def456.png',
            }),
        ]

    def test_mop_complete_sans_livelox_restaure_vide(self):
        xml = f'<MOPComplete xmlns="{MOP_NS}"></MOPComplete>'.encode()
        status, calls = self._run(xml, get_returns={})
        assert status == 'OK'
        assert ('restore', 1, {}) in calls

    def test_mop_diff_ne_touche_pas_au_livelox(self):
        xml = f'<MOPDiff xmlns="{MOP_NS}"></MOPDiff>'.encode()
        status, calls = self._run(xml, get_returns={'livelox': 'x'})
        assert status == 'OK'
        assert calls == []      # ni lecture ni restauration


class TestPreservedFieldsHelpers:

    @staticmethod
    def _conn(mock_conn, fetchone_return=None):
        cur = MagicMock()
        cur.fetchone.return_value = fetchone_return
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
        return cur

    @patch('results.mop_receiver.connection')
    def test_get_lit_organizer_livelox_logo(self, mock_conn):
        from results.mop_receiver import _get_preserved_competition_fields
        cur = self._conn(
            mock_conn,
            ('Echo 73', 'https://livelox.example/42', 'logo-abc123def456.png'),
        )

        assert _get_preserved_competition_fields(3) == {
            'organizer': 'Echo 73',
            'livelox': 'https://livelox.example/42',
            'logo': 'logo-abc123def456.png',
        }
        sql = cur.execute.call_args[0][0]
        assert 'SELECT' in sql and 'organizer' in sql and 'livelox' in sql \
            and 'logo' in sql
        assert cur.execute.call_args[0][1] == [3]

    @patch('results.mop_receiver.connection')
    def test_get_champs_partiellement_renseignes(self, mock_conn):
        """logo/organizer vides → seul livelox est conservé (dict filtré)."""
        from results.mop_receiver import _get_preserved_competition_fields
        self._conn(mock_conn, ('', 'https://livelox.example/42', ''))
        assert _get_preserved_competition_fields(3) == {
            'livelox': 'https://livelox.example/42',
        }

    @patch('results.mop_receiver.connection')
    def test_get_sans_ligne_renvoie_vide(self, mock_conn):
        from results.mop_receiver import _get_preserved_competition_fields
        self._conn(mock_conn, None)
        assert _get_preserved_competition_fields(3) == {}

    @patch('results.mop_receiver.connection')
    def test_get_ligne_vide_renvoie_vide(self, mock_conn):
        from results.mop_receiver import _get_preserved_competition_fields
        self._conn(mock_conn, ('', '', ''))
        assert _get_preserved_competition_fields(3) == {}

    @patch('results.mop_receiver.connection')
    def test_restore_reecrit_les_colonnes_vides(self, mock_conn):
        """Import muet (colonnes vides) → toutes les valeurs préservées reviennent."""
        from results.mop_receiver import _restore_preserved_competition_fields
        cur = self._conn(mock_conn, ('', '', ''))
        _restore_preserved_competition_fields(3, {
            'organizer': 'Echo 73',
            'livelox': 'https://livelox.example/42',
            'logo': 'logo-abc123def456.png',
        })
        sql, params = cur.execute.call_args[0]
        assert 'UPDATE' in sql and 'organizer' in sql and 'livelox' in sql \
            and 'logo' in sql
        assert params == ['Echo 73', 'https://livelox.example/42',
                          'logo-abc123def456.png', 3]

    @patch('results.mop_receiver.connection')
    def test_restore_ne_remplace_pas_une_valeur_explicite(self, mock_conn):
        """L'import fournit un organizer non vide → il gagne, on ne le
        réécrit pas ; livelox/logo (absents du protocole) sont restaurés."""
        from results.mop_receiver import _restore_preserved_competition_fields
        cur = self._conn(mock_conn, ('OK Melin', '', ''))
        _restore_preserved_competition_fields(3, {
            'organizer': 'Echo 73',
            'livelox': 'https://livelox.example/42',
            'logo': 'logo-abc123def456.png',
        })
        sql, params = cur.execute.call_args[0]
        assert 'UPDATE' in sql and 'organizer' not in sql
        assert 'livelox' in sql and 'logo' in sql
        assert params == ['https://livelox.example/42',
                          'logo-abc123def456.png', 3]

    @patch('results.mop_receiver.connection')
    def test_restore_sans_ligne_ne_touche_rien(self, mock_conn):
        from results.mop_receiver import _restore_preserved_competition_fields
        cur = self._conn(mock_conn, None)
        _restore_preserved_competition_fields(3, {'livelox': 'x'})
        assert cur.execute.call_count == 1     # le SELECT seulement

    @patch('results.mop_receiver.connection')
    def test_restore_toutes_colonnes_deja_pleines_ne_touche_rien(self, mock_conn):
        from results.mop_receiver import _restore_preserved_competition_fields
        cur = self._conn(mock_conn, ('A', 'B', 'C'))
        _restore_preserved_competition_fields(3, {
            'organizer': 'X', 'livelox': 'Y', 'logo': 'Z',
        })
        assert cur.execute.call_count == 1     # le SELECT seulement

    @patch('results.mop_receiver.connection')
    def test_restore_sans_champs_ninterroge_pas_la_base(self, mock_conn):
        from results.mop_receiver import _restore_preserved_competition_fields
        _restore_preserved_competition_fields(3, {})
        mock_conn.cursor.assert_not_called()

    @patch('results.mop_receiver.connection')
    def test_get_erreur_db_propage(self, mock_conn):
        """Colonne absente (setup_db non lancé) : l'import doit échouer."""
        from results.mop_receiver import _get_preserved_competition_fields
        mock_conn.cursor.side_effect = RuntimeError("Unknown column 'livelox'")
        with pytest.raises(RuntimeError, match="Unknown column"):
            _get_preserved_competition_fields(3)

    @patch('results.mop_receiver.connection')
    def test_restore_execute_update(self, mock_conn):
        from results.mop_receiver import _restore_preserved_competition_fields
        cur = self._conn(mock_conn, ('',))     # livelox vide après l'import

        _restore_preserved_competition_fields(3, {'livelox': 'https://x'})

        sql, params = cur.execute.call_args[0]
        assert 'UPDATE' in sql and '`livelox`' in sql
        assert params == ['https://x', 3]

    @patch('results.mop_receiver.connection')
    def test_restore_vide_ne_fait_rien(self, mock_conn):
        from results.mop_receiver import _restore_preserved_competition_fields
        _restore_preserved_competition_fields(3, {})
        mock_conn.cursor.assert_not_called()

    @patch('results.mop_receiver.connection')
    def test_restore_erreur_db_propage(self, mock_conn):
        """Une restauration ratée doit annuler le document MOP."""
        from results.mop_receiver import _restore_preserved_competition_fields
        mock_conn.cursor.side_effect = RuntimeError('db down')
        with pytest.raises(RuntimeError, match='db down'):
            _restore_preserved_competition_fields(3, {'logo': 'logo-abc.svg'})


class TestProcessControl:

    @patch('results.mop_receiver._upsert')
    def test_nom_poste(self, mock_upsert):
        from results.mop_receiver import process_control
        el = elem('ctrl', {'id': '70'}, text='Radio')
        process_control(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Radio'


class TestProcessOrganization:

    @patch('results.mop_receiver.connection')
    def test_delete(self, mock_conn):
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        from results.mop_receiver import process_organization
        el = elem('org', {'id': '255', 'delete': 'true'})
        process_organization(1, el)
        assert 'DELETE' in cur.execute.call_args[0][0]

    @patch('results.mop_receiver._upsert')
    def test_insertion(self, mock_upsert):
        from results.mop_receiver import process_organization
        el = elem('org', {'id': '255'}, text='Länna IF')
        process_organization(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Länna IF'

    @patch('results.mop_receiver._upsert')
    def test_attribut_nat_stocke(self, mock_upsert):
        """<org nat="SWE"> → la nationalité du club est enregistrée."""
        from results.mop_receiver import process_organization
        el = elem('org', {'id': '255', 'nat': 'swe'}, text='Länna IF')
        process_organization(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Länna IF'
        assert fields['nat'] == 'SWE'

    @patch('results.mop_receiver._upsert')
    def test_sans_attribut_nat_ne_lecrase_pas(self, mock_upsert):
        """MOPDiff partiel sans nat → pas de champ nat (pas d'écrasement)."""
        from results.mop_receiver import process_organization
        el = elem('org', {'id': '255'}, text='Länna IF')
        process_organization(1, el)
        fields = mock_upsert.call_args[0][3]
        assert 'nat' not in fields


class TestProcessCompetitorComplement:

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_base_manquant_echoue(self, mock_conn, mock_upsert):
        """<cmp> sans <base> → erreur, pas un succès silencieux."""
        from results.mop_receiver import process_competitor
        el = elem('cmp', {'id': '5'})
        with pytest.raises(ValueError, match='<base> manquant'):
            process_competitor(1, el)
        mock_upsert.assert_not_called()

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_input_renseigne_it_et_tstat(self, mock_conn, mock_upsert):
        """<input it/tstat> alimente it et tstat dans le base."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        from results.mop_receiver import process_competitor
        el = elem('cmp', {'id': '9'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'A'),
            ('input', {'it': '123', 'tstat': '2'}, None),
        ])
        process_competitor(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['it'] == 123
        assert fields['tstat'] == 2

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_base_prel_true_stocke_prel(self, mock_conn, mock_upsert):
        """prel="true" sur <base> (arrivée radio, carte non lue) → prel=1."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        from results.mop_receiver import process_competitor
        el = elem('cmp', {'id': '9'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000', 'prel': 'true'}, 'A'),
        ])
        process_competitor(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['prel'] == 1

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_base_sans_prel_efface_prel(self, mock_conn, mock_upsert):
        """Attribut prel absent (résultat officiel, carte lue) → prel=0."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        from results.mop_receiver import process_competitor
        el = elem('cmp', {'id': '9'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'A'),
        ])
        process_competitor(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['prel'] == 0

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_radio_entrees_vides_ignorees(self, mock_conn, mock_upsert):
        """'70,1;;80,2;' → les segments vides sont ignorés."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        from results.mop_receiver import process_competitor
        el = elem('cmp', {'id': '9'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000'}, 'A'),
            ('radio', {}, '70,1;;80,2;'),
        ])
        process_competitor(1, el)
        rows = cur.executemany.call_args[0][1]
        assert (1, 9, 70, 1) in rows
        assert (1, 9, 80, 2) in rows
        assert len(rows) == 2


class TestProcessTeamComplement:

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_base_manquant_echoue(self, mock_conn, mock_upsert):
        """<tm> sans <base> → erreur, pas un succès silencieux."""
        from results.mop_receiver import process_team
        el = elem('tm', {'id': '100'})
        with pytest.raises(ValueError, match='<base> manquant'):
            process_team(1, el)
        mock_upsert.assert_not_called()

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_base_prel_true_stocke_prel(self, mock_conn, mock_upsert):
        """prel="true" sur <tm><base> → prel=1."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        from results.mop_receiver import process_team
        el = elem('tm', {'id': '100'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '1',
                      'st': '0', 'rt': '3000', 'prel': 'true'}, 'Équipe A'),
        ])
        process_team(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['prel'] == 1


class TestProcessMopXmlFrozen:

    @patch('results.mop_receiver.transaction')
    def test_competition_gelée_retourne_frozen(self, mock_tx):
        cur = MagicMock()
        cur.fetchone.return_value = (1,)
        with patch('results.mop_receiver.connection') as mock_conn:
            mock_conn.cursor.return_value.__enter__ = lambda s: cur
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            from results.mop_receiver import process_mop_xml
            assert process_mop_xml(1, b'<MOPDiff></MOPDiff>') == 'FROZEN'
        mock_tx.atomic.assert_not_called()

    def test_erreur_db_verification_gel_retourne_error(self):
        """Une base indisponible ne doit jamais produire un OK (fail-closed)."""
        with patch('results.mop_receiver.connection') as mock_conn, \
             patch('results.mop_receiver.transaction') as mock_tx, \
             patch('results.mop_receiver.clear_competition') as mock_clear:
            mock_conn.cursor.side_effect = RuntimeError('db down')
            from results.mop_receiver import process_mop_xml
            status = process_mop_xml(1, b'<MOPComplete></MOPComplete>')
            assert status == 'ERROR'
            mock_tx.atomic.assert_not_called()
            mock_clear.assert_not_called()

    @patch('results.mop_receiver.transaction')
    def test_exception_processeur_annule_tout(self, mock_tx):
        """Une exception sur <cmp> annule le document entier (pas de OK partiel)."""
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)
        xml = '<MOPDiff><cmp id="1"><base name="x"/></cmp><ctrl id="1"/></MOPDiff>'.encode()
        boom = MagicMock(side_effect=RuntimeError('sur <cmp>'))
        ok = MagicMock(return_value=None)
        with patch('results.mop_receiver._competition_is_frozen', return_value=False), \
             patch.dict('results.mop_receiver.PROCESSORS', {'cmp': boom, 'ctrl': ok}):
            from results.mop_receiver import process_mop_xml
            status = process_mop_xml(1, xml)
        assert status == 'ERROR'
        ok.assert_not_called()

    @patch('results.mop_receiver.transaction')
    def test_date_invalide_annule_tout(self, mock_tx):
        """Une date refusée par la base fait échouer le document (pas de OK)."""
        from django.db import DataError
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)
        xml = (b'<MOPDiff><competition date="pas-une-date" '
               b'organizer="OK">X</competition></MOPDiff>')
        with patch('results.mop_receiver._competition_is_frozen', return_value=False), \
             patch('results.mop_receiver._upsert',
                   side_effect=DataError('Incorrect date value')):
            from results.mop_receiver import process_mop_xml
            status = process_mop_xml(1, xml)
        assert status == 'ERROR'

    @patch('results.mop_receiver.transaction')
    def test_tag_inconnu_ignore_sans_exception(self, mock_tx):
        """Un tag sans processeur enregistré est ignoré (logger.debug)."""
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)
        xml = '<MOPDiff><tagInconnu id="42"/></MOPDiff>'.encode()
        with patch('results.mop_receiver._competition_is_frozen', return_value=False):
            from results.mop_receiver import process_mop_xml
            assert process_mop_xml(1, xml) == 'OK'

    @patch('results.mop_receiver.transaction')
    def test_colonne_preservee_absente_annule_tout(self, mock_tx):
        """Un schéma incomplet fait échouer le document avant le clear."""
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)
        with patch('results.mop_receiver._competition_is_frozen', return_value=False), \
             patch('results.mop_receiver._get_preserved_competition_fields',
                   side_effect=RuntimeError("Unknown column 'livelox'")), \
             patch('results.mop_receiver.clear_competition') as mock_clear:
            from results.mop_receiver import process_mop_xml
            status = process_mop_xml(1, b'<MOPComplete></MOPComplete>')
        assert status == 'ERROR'
        mock_clear.assert_not_called()

    @patch('results.mop_receiver.transaction')
    def test_restauration_preservee_echouee_annule_tout(self, mock_tx):
        """Une restauration ratée annule aussi le document (jamais de OK)."""
        mock_tx.atomic.return_value.__enter__ = lambda s: s
        mock_tx.atomic.return_value.__exit__  = MagicMock(return_value=False)
        with patch('results.mop_receiver._competition_is_frozen', return_value=False), \
             patch('results.mop_receiver._get_preserved_competition_fields',
                   return_value={'logo': 'logo-abc.svg'}), \
             patch('results.mop_receiver.clear_competition'), \
             patch('results.mop_receiver._restore_preserved_competition_fields',
                   side_effect=RuntimeError('db down')):
            from results.mop_receiver import process_mop_xml
            status = process_mop_xml(1, b'<MOPComplete></MOPComplete>')
        assert status == 'ERROR'


#  Tests pour les nouvelles fonctionnalités MOP 

class TestProcessControlDelete:
    """Tests pour la suppression des contrôles (delete attribute)."""

    @patch('results.mop_receiver.connection')
    def test_delete_control(self, mock_conn):
        """<ctrl delete="true" id="70"> doit supprimer le contrôle."""
        from results.mop_receiver import process_control
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('ctrl', {'id': '70', 'delete': 'true'})
        process_control(1, el)

        sql = cur.execute.call_args[0][0]
        assert 'DELETE' in sql
        assert 'mopControl' in sql


class TestProcessCompetitionDelete:
    """Tests pour la suppression de la compétition (delete attribute)."""

    @patch('results.mop_receiver.clear_competition')
    def test_delete_competition(self, mock_clear):
        """<competition delete="true"> doit effacer toute la compétition."""
        from results.mop_receiver import process_competition

        el = elem('competition', {'delete': 'true'})
        process_competition(1, el)

        mock_clear.assert_called_once_with(1)


class TestProcessCompetitionZerotime:
    """Tests pour l'attribut zerotime sur competition."""

    @patch('results.mop_receiver._upsert')
    def test_zerotime_attribut(self, mock_upsert):
        """<competition zerotime="09:00:00"> doit stocker zerotime."""
        from results.mop_receiver import process_competition

        el = elem('competition',
                  {'date': '2024-01-01', 'organizer': 'OK',
                   'zerotime': '09:00:00'}, text='Test')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['zerotime'] == '09:00:00'

    @patch('results.mop_receiver._upsert')
    def test_sans_zerotime_ne_lecrase_pas(self, mock_upsert):
        """MOPDiff partiel sans zerotime ne doit pas effacer la valeur existante."""
        from results.mop_receiver import process_competition

        el = elem('competition',
                  {'date': '2024-01-01', 'organizer': 'OK'}, text='Test')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert 'zerotime' not in fields


class TestProcessCompetitorCompeting:
    """Tests pour l'attribut competing sur cmp."""

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_competing_true(self, mock_conn, mock_upsert):
        """<cmp competing="true"> doit stocker competing=1."""
        from results.mop_receiver import process_competitor
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1', 'competing': 'true'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '0', 'st': '0', 'rt': '0'}, 'Test'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['competing'] == 1

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_competing_false(self, mock_conn, mock_upsert):
        """<cmp sans competing> doit stocker competing=0."""
        from results.mop_receiver import process_competitor
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '0', 'st': '0', 'rt': '0'}, 'Test'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['competing'] == 0

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_competing_explicit_false(self, mock_conn, mock_upsert):
        """<cmp competing="false"> doit stocker competing=0."""
        from results.mop_receiver import process_competitor
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1', 'competing': 'false'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '0', 'st': '0', 'rt': '0'}, 'Test'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['competing'] == 0


class TestNameAttribute:
    """Tests pour l'attribut name sur les éléments."""

    @patch('results.mop_receiver._upsert')
    def test_competition_name_attribute(self, mock_upsert):
        """<competition name="Test"> doit utiliser l'attribut name."""
        from results.mop_receiver import process_competition

        el = elem('competition',
                  {'date': '2024-01-01', 'organizer': 'OK',
                   'name': 'Test Competition'}, text='Old Name')
        process_competition(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Test Competition'

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_ctrl_name_attribute(self, mock_conn, mock_upsert):
        """<ctrl name="Radio"> doit utiliser l'attribut name."""
        from results.mop_receiver import process_control
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('ctrl', {'id': '70', 'name': 'Radio Control'}, text='Old Name')
        process_control(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Radio Control'

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_cls_name_attribute(self, mock_conn, mock_upsert):
        """<cls name="H21E"> doit utiliser l'attribut name."""
        from results.mop_receiver import process_class
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('cls', {'id': '1', 'ord': '10', 'name': 'H21E'}, text='Old Name')
        process_class(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'H21E'

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_org_name_attribute(self, mock_conn, mock_upsert):
        """<org name="Club"> doit utiliser l'attribut name."""
        from results.mop_receiver import process_organization
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('org', {'id': '1', 'name': 'Test Club'}, text='Old Name')
        process_organization(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Test Club'

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_cmp_name_attribute(self, mock_conn, mock_upsert):
        """<cmp name="Runner"> doit utiliser l'attribut name."""
        from results.mop_receiver import process_competitor
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('cmp', {'id': '1', 'name': 'Test Runner'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '0', 'st': '0', 'rt': '0'}, 'Old Name'),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Test Runner'

    @patch('results.mop_receiver._upsert')
    @patch('results.mop_receiver.connection')
    def test_tm_name_attribute(self, mock_conn, mock_upsert):
        """<tm name="Team A"> doit utiliser l'attribut name."""
        from results.mop_receiver import process_team
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__ = MagicMock(return_value=False)

        el = elem('tm', {'id': '1', 'name': 'Test Team'}, children=[
            ('base', {'org': '1', 'cls': '1', 'stat': '0', 'st': '0', 'rt': '0'}, 'Old Name'),
        ])
        process_team(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['name'] == 'Test Team'


# ── Attributs course au score (MOP : usescore/tlimit sur <cls>, score/penalty sur <base>) ──

class TestScoreRaceAttributes:
    """Course au score : <cls usescore="true" tlimit="45000"> et
    <base … score="68" penalty="0">. Stockés seulement si présents."""

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_cls_usescore_tlimit_stockes(self, mock_upsert, mock_link, mock_conn):
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
        el = elem('cls', {'id': '1', 'ord': '10', 'radio': '',
                          'usescore': 'true', 'tlimit': '45000'}, text='Dame')
        process_class(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['usescore'] == 1
        assert fields['tlimit'] == 45000

    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_cls_sans_usescore_non_ecrase(self, mock_upsert, mock_link):
        """MOPDiff partiel sans usescore : la colonne n'est pas touchée."""
        el = elem('cls', {'id': '1', 'ord': '10', 'radio': '70'}, text='H21E')
        process_class(1, el)
        fields = mock_upsert.call_args[0][3]
        assert 'usescore' not in fields
        assert 'tlimit' not in fields

    @patch('results.mop_receiver._update_link_table')
    @patch('results.mop_receiver._upsert')
    def test_cls_usescore_false(self, mock_upsert, mock_link):
        el = elem('cls', {'id': '2', 'ord': '20', 'radio': '31', 'usescore': 'false'}, text='H21')
        process_class(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['usescore'] == 0

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_cmp_score_penalty_stockes(self, mock_upsert, mock_conn):
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '460', 'card': '8090468'}, children=[
            ('base', {'org': '404', 'cls': '2', 'stat': '1', 'st': '378000',
                      'rt': '37990', 'score': '68', 'penalty': '0',
                      'bib': 'H75', 'nat': 'FRA'}, 'KELLER, Jacques'),
            ('input', {'it': '0', 'tstat': '1'}, None),
        ])
        process_competitor(1, el)

        fields = mock_upsert.call_args[0][3]
        assert fields['score'] == 68
        assert fields['penalty'] == 0

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_cmp_sans_score_non_ecrase(self, mock_upsert, mock_conn):
        """MOPDiff partiel sans score/penalty : colonnes non touchées."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '5490'}, children=[
            ('base', {'org': '515', 'cls': '1', 'stat': '1',
                      'st': '370800', 'rt': '71480'}, 'Jonas Svensson'),
        ])
        process_competitor(1, el)
        fields = mock_upsert.call_args[0][3]
        assert 'score' not in fields
        assert 'penalty' not in fields

    @patch('results.mop_receiver.connection')
    @patch('results.mop_receiver._upsert')
    def test_cmp_penalty_stockes(self, mock_upsert, mock_conn):
        """ pénalité > 0 (temps limite dépassé) bien transmise."""
        cur = MagicMock()
        mock_conn.cursor.return_value.__enter__ = lambda s: cur
        mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)

        el = elem('cmp', {'id': '47399'}, children=[
            ('base', {'org': '615', 'cls': '2', 'stat': '1', 'st': '378000',
                      'rt': '66620', 'score': '1', 'penalty': '37'},
             'PAYEN, Julian'),
        ])
        process_competitor(1, el)
        fields = mock_upsert.call_args[0][3]
        assert fields['score'] == 1
        assert fields['penalty'] == 37
