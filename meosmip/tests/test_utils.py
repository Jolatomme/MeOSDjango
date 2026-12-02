"""Tests des utilitaires MIP : normalisation et construction XML."""

import pytest

from meosmip.utils import (
    build_mip_xml,
    normalize_bib,
    normalize_card,
    normalize_name,
)


# ─── normalize_name ───────────────────────────────────────────────────────────

class TestNormalizeName:

    def test_accents_et_casse(self):
        assert normalize_name('Élodie  DUPONT') == 'elodie dupont'

    def test_espaces_multiples(self):
        assert normalize_name('  Jean\t Paul \n') == 'jean paul'

    def test_none_et_vide(self):
        assert normalize_name(None) == ''
        assert normalize_name('') == ''

    def test_chiffres(self):
        assert normalize_name('Coureur 42') == 'coureur 42'


# ─── normalize_card ───────────────────────────────────────────────────────────

class TestNormalizeCard:

    @pytest.mark.parametrize('value,expected', [
        ('123', '123'),
        ('00123', '123'),
        (123, '123'),
        (' 456 ', '456'),
    ])
    def test_numerique(self, value, expected):
        assert normalize_card(value) == expected

    @pytest.mark.parametrize('value', [None, '', '  ', 'abc', '12a', 0, '0'])
    def test_invalide(self, value):
        assert normalize_card(value) == ''


# ─── normalize_bib ────────────────────────────────────────────────────────────

class TestNormalizeBib:

    @pytest.mark.parametrize('value,expected', [
        ('7', '7'),
        ('007', '7'),
        (7, '7'),
        ('A12', 'a12'),
    ])
    def test_valeurs(self, value, expected):
        assert normalize_bib(value) == expected

    @pytest.mark.parametrize('value', [None, '', '   '])
    def test_vide(self, value):
        assert normalize_bib(value) == ''


# ─── build_mip_xml ────────────────────────────────────────────────────────────

class TestBuildMipXml:

    def test_document_vide(self):
        xml = build_mip_xml([], 12)
        assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>')
        assert '<MIPData xmlns="http://www.melin.nu/mip" lastid="12">' in xml
        assert '</MIPData>' in xml
        assert '<entry' not in xml

    def test_firstid_optionnel(self):
        xml = build_mip_xml([], 12, firstid=7)
        assert 'firstid="7"' in xml

    def test_entree_complete(self):
        xml = build_mip_xml([{
            'local_id': 103,
            'class_id': 17,
            'name': 'Hallman, Rutger',
            'card': '12345',
            'bib': '101',
            'status': 'NS',
        }], 4)
        assert '<entry localId="103" classid="17">' in xml
        assert '<name>Hallman, Rutger</name>' in xml
        assert '<card>12345</card>' in xml
        assert '<bib>101</bib>' in xml
        assert '<status>NS</status>' in xml

    def test_champs_optionnels_absents(self):
        xml = build_mip_xml([{
            'local_id': 1,
            'name': 'Alice',
            'card': '',
            'bib': '',
            'status': '',
        }], 1)
        assert '<card>' not in xml
        assert '<bib>' not in xml
        assert '<status>' not in xml

    def test_classid_absent(self):
        xml = build_mip_xml([{
            'local_id': 1, 'class_id': None, 'name': 'Alice',
        }], 1)
        assert '<entry localId="1">' in xml

    def test_echappe_le_nom(self):
        xml = build_mip_xml([{
            'local_id': 1, 'name': 'A & B <C> "D"',
        }], 1)
        assert 'A &amp; B &lt;C&gt; "D"' in xml

    def test_plusieurs_entrees(self):
        xml = build_mip_xml([
            {'local_id': 1, 'name': 'Alice', 'card': '11'},
            {'local_id': 2, 'name': 'Bob', 'status': 'OK'},
        ], 2)
        assert xml.count('<entry ') == 2
