"""Normalisation des identifiants et construction du XML MIP."""

import re
import unicodedata
from xml.sax.saxutils import escape


def normalize_name(value):
    """Nom comparable : accents supprimés, casse et espaces normalisés."""
    if value is None:
        return ''
    text = unicodedata.normalize('NFKD', str(value))
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold()
    return re.sub(r'\s+', ' ', text).strip()


def normalize_card(value):
    """Puce comparable, sous forme numérique sans zéros de tête.

    Retourne ``''`` pour une valeur absente, non numérique ou nulle : le
    protocole MIP attend un entier strictement positif dans ``<card>``.
    """
    if value is None:
        return ''
    text = str(value).strip()
    if not text.isdigit():
        return ''
    number = int(text)
    return str(number) if number > 0 else ''


def normalize_bib(value):
    """Dossard comparable (numérique sans zéros de tête, sinon casse)."""
    if value is None:
        return ''
    text = str(value).strip()
    if not text:
        return ''
    if text.isdigit():
        return str(int(text))
    return text.casefold()


def build_mip_xml(entries, lastid, firstid=None):
    """Construit un document ``MIPData`` lisible par le client MeOS.

    ``entries`` est une liste de dictionnaires avec les clés ``local_id``,
    ``class_id``, ``name``, ``card``, ``bib`` et ``status``. Le format suit
    ``Docs/mip.xsd`` pour les entrées ; ``<status>`` est documenté par le PDF
    du protocole (le XSD ne le déclare pas encore).
    """
    attributes = [
        'xmlns="http://www.melin.nu/mip"',
        f'lastid="{int(lastid)}"',
    ]
    if firstid is not None:
        attributes.append(f'firstid="{int(firstid)}"')

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<MIPData {" ".join(attributes)}>',
    ]
    for entry in entries:
        entry_attrs = [f'localId="{int(entry["local_id"])}"']
        if entry.get('class_id') is not None:
            entry_attrs.append(f'classid="{int(entry["class_id"])}"')
        lines.append(f'  <entry {" ".join(entry_attrs)}>')
        lines.append(f'    <name>{escape(str(entry.get("name", "")))}</name>')
        if entry.get('card'):
            lines.append(f'    <card>{escape(str(entry["card"]))}</card>')
        if entry.get('bib'):
            lines.append(f'    <bib>{escape(str(entry["bib"]))}</bib>')
        if entry.get('status'):
            lines.append(f'    <status>{escape(str(entry["status"]))}</status>')
        lines.append('  </entry>')
    lines.append('</MIPData>')
    return '\n'.join(lines)
