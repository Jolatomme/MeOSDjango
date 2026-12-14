"""
mop_receiver.py — Réception des mises à jour MeOS en temps réel.

MeOS pousse du XML vers cette URL à chaque changement de résultat.
Équivalent Python/Django du update.php de MeOS Online Results.

Format XML MeOS (MOP - MeOS Online Protocol) :
  Racine   : <MOPComplete> (reset complet) ou <MOPDiff> (mise à jour partielle)
  Namespace: xmlns="http://www.melin.nu/mop"
  Enfants  : <cmp>, <tm>, <cls>, <org>, <ctrl>, <competition>

Référence : MeOS Online Protocol (mop.xsd)
"""

import logging
import re
from xml.etree import ElementTree as ET

from django.db import connection, transaction

logger = logging.getLogger(__name__)

# Namespace MeOS MOP
MOP_NS = 'http://www.melin.nu/mop'


# ─── Réponse MOP ──────────────────────────────────────────────────────────────

MOP_STATUS_XML = '<?xml version="1.0"?><MOPStatus status="{status}"></MOPStatus>'


def mop_response(status: str) -> str:
    """Retourne le XML de statut attendu par MeOS."""
    return MOP_STATUS_XML.format(status=status)


# ─── Utilitaire namespace ──────────────────────────────────────────────────────

_NS_RE = re.compile(r'^\{[^}]+\}')


def _strip_ns(tag: str) -> str:
    """Supprime le préfixe de namespace d'un tag ElementTree.

    '{http://www.melin.nu/mop}MOPComplete' → 'MOPComplete'
    """
    return _NS_RE.sub('', tag)


def _find(elem: ET.Element, local_name: str) -> ET.Element | None:
    """Cherche un élément enfant par nom local, avec ou sans namespace."""
    # Chercher d'abord avec le namespace MeOS, puis sans namespace
    result = elem.find(f'{{{MOP_NS}}}{local_name}')
    if result is None:
        result = elem.find(local_name)
    return result


def _parse_id(value_str: str) -> int:
    """Extrait le numéro entier d'un identifiant MeOS en ignorant les suffixes parasites.

    MeOS peut suffixer les identifiants de postes avec "-1" ou d'autres
    caractères non numériques (ex: "31-1" → 31, "70" → 70).
    Seule la séquence de chiffres en tête de chaîne est conservée ; un
    signe négatif initial est conservé (l'identifiant du boîtier d'arrivée
    radio peut être hors plage positive, ex. "-77").

    Raises:
        ValueError: si aucun chiffre n'est trouvé en tête.
    """
    m = re.match(r'(-?\d+)', value_str.strip())
    if not m:
        raise ValueError(f"Identifiant invalide : {value_str!r}")
    return int(m.group(1))


# ─── Reset complet ────────────────────────────────────────────────────────────

MEOS_TABLES = [
    'mopRadio', 'mopClassControl', 'mopTeamMember',
    'mopCompetitor', 'mopTeam', 'mopOrganization',
    'mopClass', 'mopControl', 'mopCompetition',
]


def clear_competition(cid: int):
    """Efface toutes les données d'une compétition (MOPComplete)."""
    with connection.cursor() as cur:
        for table in MEOS_TABLES:
            cur.execute(f"DELETE FROM `{table}` WHERE cid = %s", [cid])
    logger.info("clear_competition: cid=%s effacé", cid)


# Champs de mopCompetition gérés côté site (formulaire admin/gestion) et que
# MeOS efface à chaque MOPComplete : on les préserve.
#   - livelox/logo : absents du protocole MOP → toujours réécrits ;
#   - organizer   : présent dans le protocole → un import ne l'efface jamais,
#     mais une valeur explicite (MeOS/IOF non vide) reste prioritaire.
PRESERVED_COMPETITION_FIELDS = ('organizer', 'livelox', 'logo')


def _get_preserved_competition_fields(cid: int) -> dict:
    """Lit les champs à préserver avant clear_competition (MOPComplete).

    Lève l'exception si la lecture échoue : un schéma incomplet (colonne
    préservée absente) doit faire échouer tout le document MOP,
    jamais produire un ``OK`` après un import partiel.
    """
    cols = ", ".join(f"`{c}`" for c in PRESERVED_COMPETITION_FIELDS)
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT {cols} FROM `mopCompetition` WHERE cid=%s AND id=1",
            [cid],
        )
        row = cur.fetchone()
    if not row:
        return {}
    return {
        col: value
        for col, value in zip(PRESERVED_COMPETITION_FIELDS, row)
        if value
    }


def _restore_preserved_competition_fields(cid: int, fields: dict):
    """Réécrit les champs préservés après réinsertion (MOPComplete).

    Un champ préservé n'est jamais effacé par un import : il n'est réécrit
    que si la valeur fraîchement importée est vide — une valeur explicite de
    l'import (organizer MeOS/IOF renseigné) reste prioritaire. livelox/logo
    n'existent pas dans le protocole MOP : toujours vides après import, donc
    toujours restaurés.
    """
    if not fields:
        return
    cols = list(fields)
    select_clause = ", ".join(f"`{c}`" for c in cols)
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT {select_clause} FROM `mopCompetition` WHERE cid=%s AND id=1",
            [cid],
        )
        row = cur.fetchone()
        if not row:
            return
        restore = {
            col: value
            for col, value, current in zip(cols, fields.values(), row)
            if value and not (current or '')
        }
        if not restore:
            return
        set_clause = ", ".join(f"`{k}`=%s" for k in restore)
        cur.execute(
            f"UPDATE `mopCompetition` SET {set_clause} WHERE cid=%s AND id=1",
            list(restore.values()) + [cid],
        )


# ─── Helpers bas niveau ───────────────────────────────────────────────────────

def _upsert(table: str, cid: int, id_: int, fields: dict):
    """INSERT ou UPDATE selon l'existence de la ligne (cid, id)."""
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT 1 FROM `{table}` WHERE cid=%s AND id=%s",
            [cid, id_]
        )
        exists = cur.fetchone()

        set_clause = ", ".join(f"`{k}`=%s" for k in fields)
        values     = list(fields.values())

        if exists:
            cur.execute(
                f"UPDATE `{table}` SET {set_clause} WHERE cid=%s AND id=%s",
                values + [cid, id_]
            )
        else:
            col_clause = ", ".join(f"`{k}`" for k in fields)
            ph_clause  = ", ".join(["%s"] * len(fields))
            cur.execute(
                f"INSERT INTO `{table}` (cid, id, {col_clause}) "
                f"VALUES (%s, %s, {ph_clause})",
                [cid, id_] + values
            )


def _update_link_table(table: str, cid: int, id_: int,
                       field_name: str, encoded: str):
    """Recharge une table de liaison (mopClassControl, mopTeamMember).

    Format encoded : "v1,v2;v3,v4"
      - ';' sépare les fractions (leg), numérotées à partir de 1
      - ',' sépare les éléments au sein d'une fraction (ord, base 0)

    Exemples :
      "70"         → leg=1 ord=0 value=70
      "31,32;33"   → leg=1 ord=0 ctrl=31 / leg=1 ord=1 ctrl=32 / leg=2 ord=0 ctrl=33
      "101,102;103"→ leg=1 ord=0 rid=101 / leg=1 ord=1 rid=102 / leg=2 ord=0 rid=103
    """
    with connection.cursor() as cur:
        cur.execute(
            f"DELETE FROM `{table}` WHERE cid=%s AND id=%s",
            [cid, id_]
        )
        rows = []
        for leg_num, leg_str in enumerate(encoded.split(';'), start=1):
            leg_str = leg_str.strip()
            if not leg_str:
                continue
            for ord_idx, value_str in enumerate(leg_str.split(',')):
                value_str = value_str.strip()
                if value_str:
                    rows.append((cid, id_, leg_num, ord_idx, _parse_id(value_str)))

        if rows:
            cur.executemany(
                f"INSERT INTO `{table}` (cid, id, leg, ord, `{field_name}`) "
                f"VALUES (%s, %s, %s, %s, %s)",
                rows
            )


# ─── Processeurs par type d'élément ──────────────────────────────────────────

def process_competition(cid: int, elem: ET.Element):
    """
    <competition date="2012-08-12" organizer="OK Linné"
                 homepage="http://..." zerotime="09:00:00">
      Nom de la compétition
    </competition>
    <competition delete="true"></competition>
    """
    if elem.get('delete') == 'true':
        clear_competition(cid)
        return

    fields = {
        'name':      (elem.text or '').strip(),
        'date':      elem.get('date', '2000-01-01'),
        'organizer': elem.get('organizer', ''),
        'homepage':  elem.get('homepage', ''),
    }
    
    # Nom : peut aussi être dans l'attribut name (en plus du texte)
    name_attr = elem.get('name')
    if name_attr is not None:
        fields['name'] = name_attr.strip()
    
    # zerotime : heure de référence pour les temps de course (optionnel)
    # Stocké dans mopCompetition si présent dans le XML
    zerotime_attr = elem.get('zerotime')
    if zerotime_attr is not None:
        fields['zerotime'] = zerotime_attr.strip()

    # Un import ne doit pas effacer un organisateur renseigné côté site
    # (admin/gestion) : seule une valeur explicite (MeOS/IOF) le remplace.
    # Sur MOPComplete la ligne vient d'être effacée (clear_competition), la
    # préservation se fait via PRESERVED_COMPETITION_FIELDS ; sur MOPDiff la
    # ligne existe encore, on garde donc la valeur courante.
    if not fields['organizer']:
        with connection.cursor() as cur:
            cur.execute(
                "SELECT organizer FROM `mopCompetition` WHERE cid=%s AND id=1",
                [cid],
            )
            row = cur.fetchone()
        if row and row[0]:
            fields.pop('organizer')

    _upsert('mopCompetition', cid, 1, fields)


def process_control(cid: int, elem: ET.Element):
    """<ctrl id="70">Radio</ctrl>
    <ctrl id="70" delete="true"></ctrl>
    """
    id_ = int(elem.get('id'))

    if elem.get('delete') == 'true':
        with connection.cursor() as cur:
            cur.execute(
                "DELETE FROM mopControl WHERE cid=%s AND id=%s",
                [cid, id_]
            )
        return

    fields = {
        'name': (elem.text or '').strip(),
    }
    
    # Nom : peut aussi être dans l'attribut name (en plus du texte)
    name_attr = elem.get('name')
    if name_attr is not None:
        fields['name'] = name_attr.strip()
    
    _upsert('mopControl', cid, id_, fields)


def process_class(cid: int, elem: ET.Element):
    """
    <cls id="1" ord="10" radio="70">H21E</cls>
    <cls id="2" ord="20" radio="31,32;33">Relais</cls>  ← leg1: 31,32 / leg2: 33
    <cls id="3" ord="30" radio="">H35</cls>             ← pas de radio
    <cls id="4" ord="40" radio="" usescore="true" tlimit="45000">Score</cls>

    BUG CORRIGÉ : radio est un ATTRIBUT, pas un élément enfant.
    Course au score : attributs usescore="true" et tlimit (dixièmes).
    """
    id_ = int(elem.get('id'))

    if elem.get('delete') == 'true':
        with connection.cursor() as cur:
            # Nettoyer aussi les contrôles associés
            cur.execute(
                "DELETE FROM mopClassControl WHERE cid=%s AND id=%s",
                [cid, id_]
            )
            cur.execute(
                "DELETE FROM mopClass WHERE cid=%s AND id=%s",
                [cid, id_]
            )
        return

    name = (elem.text or '').strip()
    # Nom : peut aussi être dans l'attribut name (en plus du texte)
    name_attr = elem.get('name')
    if name_attr is not None:
        name = name_attr.strip()
    
    ord_ = int(elem.get('ord', 0))
    fields = {'name': name, 'ord': ord_}

    # Course au score : attributs usescore / tlimit — stockés seulement s'ils
    # sont présents, pour ne pas écraser les valeurs d'un MOPDiff partiel.
    usescore_attr = elem.get('usescore')
    if usescore_attr is not None:
        fields['usescore'] = 1 if usescore_attr.strip().lower() == 'true' else 0
    tlimit_attr = elem.get('tlimit')
    if tlimit_attr is not None and tlimit_attr.strip():
        fields['tlimit'] = int(tlimit_attr.strip())

    _upsert('mopClass', cid, id_, fields)

    # radio est un ATTRIBUT (ex: radio="70" ou radio="31,32;33" ou radio="")
    radio_attr = elem.get('radio', '').strip()
    if radio_attr:
        _update_link_table('mopClassControl', cid, id_, 'ctrl', radio_attr)
    else:
        # Pas de radio : supprimer les éventuels anciens contrôles
        with connection.cursor() as cur:
            cur.execute(
                "DELETE FROM mopClassControl WHERE cid=%s AND id=%s",
                [cid, id_]
            )


def process_organization(cid: int, elem: ET.Element):
    """
    <org id="255" nat="SWE">Länna IF</org>
    <org delete="true" id="515"></org>

    nat = nationalité de l'organisation (code 3 lettres) — stockée si
    présente, non effacée lors d'un MOPDiff sans attribut nat.
    """
    id_ = int(elem.get('id'))

    if elem.get('delete') == 'true':
        with connection.cursor() as cur:
            cur.execute(
                "DELETE FROM mopOrganization WHERE cid=%s AND id=%s",
                [cid, id_]
            )
        return

    name = (elem.text or '').strip()
    # Nom : peut aussi être dans l'attribut name (en plus du texte)
    name_attr = elem.get('name')
    if name_attr is not None:
        name = name_attr.strip()
    
    fields = {
        'name': name,
    }

    # Nationalité : seulement si l'attribut est présent, pour ne pas
    # écraser une valeur existante lors d'un MOPDiff partiel sans nat.
    nat_attr = elem.get('nat')
    if nat_attr is not None:
        fields['nat'] = nat_attr.strip().upper()[:8]

    _upsert('mopOrganization', cid, id_, fields)


def process_competitor(cid: int, elem: ET.Element):
    """
    <cmp id="5490" card="12345" competing="true">
      <base org="515" cls="1" stat="1" st="370800" rt="71480"
            bib="100" nat="SWE" prel="true">Jonas Svensson</base>
      <input it="0" tstat="1"/>
      <radio>70,27160</radio>          ← ctrl_id,rt  séparés par ;
    </cmp>

    Attributs notables (stockés si présents) :
      card    : numéro de puce SI (SIAC)
      bib     : dossard (sur <base>)
      nat     : nationalité (code 3 lettres, sur <base>)
      stat=0  : Unknown (en course)
      stat=1  : OK
      stat=15 : OCC (Out-of-competition, v3.7)
      prel    : résultat préliminaire (arrivé mais carte non lue) — attribut
                "true" sur <base> ; absent = résultat officiel (carte lue).
      competing : a pointé mais pas encore arrivé — attribut "true" sur <cmp>
      score   : points du coureur en course au score (attribut sur <base>)
      penalty : pénalité en points (attribut sur <base>)
    """
    id_ = int(elem.get('id'))

    if elem.get('delete') == 'true':
        with connection.cursor() as cur:
            cur.execute(
                "DELETE FROM mopCompetitor WHERE cid=%s AND id=%s",
                [cid, id_]
            )
            cur.execute(
                "DELETE FROM mopRadio WHERE cid=%s AND id=%s",
                [cid, id_]
            )
        return

    base = _find(elem, 'base')
    if base is None:
        raise ValueError(f"process_competitor: <base> manquant pour id={id_}")

    fields = {
        'name':  (base.text or '').strip(),
        'org':   int(base.get('org', 0)),
        'cls':   int(base.get('cls', 0)),
        'stat':  int(base.get('stat', 0)),
        'st':    int(base.get('st', 0)),
        'rt':    int(base.get('rt', 0)),
        'prel':  1 if base.get('prel') == 'true' else 0,
        'competing': 1 if elem.get('competing') == 'true' else 0,
    }
    
    # Nom : peut aussi être dans l'attribut name de <cmp> (en plus de base.text)
    name_attr = elem.get('name')
    if name_attr is not None:
        fields['name'] = name_attr.strip()

    # Dossard : seulement si l'attribut est présent, pour ne pas
    # écraser une valeur existante lors d'un MOPDiff partiel sans bib.
    bib_attr = base.get('bib')
    if bib_attr is not None:
        fields['bib'] = bib_attr.strip()

    # Numéro de puce : seulement si l'attribut est présent, pour ne pas
    # écraser une valeur existante lors d'un MOPDiff partiel sans card.
    # card="0" → le numéro doit être retiré (on stocke '' pour l'effacer).
    card_attr = elem.get('card')
    if card_attr is not None:
        card_value = card_attr.strip()
        fields['card'] = '' if card_value == '0' else card_value

    # Nationalité : seulement si l'attribut est présent, pour ne pas
    # écraser une valeur existante lors d'un MOPDiff partiel sans nat.
    nat_attr = base.get('nat')
    if nat_attr is not None:
        fields['nat'] = nat_attr.strip().upper()[:8]

    # Course au score : score / pénalité remontés par le MOP — stockés
    # seulement si présents (NULL sinon, pour distinguer « non envoyé »).
    score_attr = base.get('score')
    if score_attr is not None and score_attr.strip():
        fields['score'] = int(float(score_attr.strip()))
    penalty_attr = base.get('penalty')
    if penalty_attr is not None and penalty_attr.strip():
        fields['penalty'] = int(float(penalty_attr.strip()))

    inp = _find(elem, 'input')
    if inp is not None:
        fields['it']    = int(inp.get('it', 0))
        fields['tstat'] = int(inp.get('tstat', 0))

    _upsert('mopCompetitor', cid, id_, fields)

    # Temps radio : toujours supprimer et réinsérer
    radio_elem = _find(elem, 'radio')
    with connection.cursor() as cur:
        cur.execute(
            "DELETE FROM mopRadio WHERE cid=%s AND id=%s",
            [cid, id_]
        )
        if radio_elem is not None and radio_elem.text:
            rows = []
            for entry in radio_elem.text.strip().split(';'):
                entry = entry.strip()
                if not entry:
                    continue
                parts = entry.split(',')
                if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                    rows.append((
                        cid, id_,
                        _parse_id(parts[0]),
                        int(parts[1].strip()),
                    ))
            if rows:
                cur.executemany(
                    "REPLACE INTO mopRadio (cid, id, ctrl, rt) "
                    "VALUES (%s, %s, %s, %s)",
                    rows
                )


def process_team(cid: int, elem: ET.Element):
    """
    <tm id="456">
      <base org="3" cls="10" stat="1" st="0" rt="12000">Equipe A</base>
      <r>101,102;103</r>   ← membres : leg1=rid101,rid102 / leg2=rid103
    </tm>

    rt et stat sont le résultat TOTAL de l'équipe (défini par le dernier leg).
    """
    id_ = int(elem.get('id'))

    if elem.get('delete') == 'true':
        with connection.cursor() as cur:
            cur.execute(
                "DELETE FROM mopTeam WHERE cid=%s AND id=%s",
                [cid, id_]
            )
            cur.execute(
                "DELETE FROM mopTeamMember WHERE cid=%s AND id=%s",
                [cid, id_]
            )
        return

    base = _find(elem, 'base')
    if base is None:
        raise ValueError(f"process_team: <base> manquant pour id={id_}")

    fields = {
        'name': (base.text or '').strip(),
        'org':  int(base.get('org', 0)),
        'cls':  int(base.get('cls', 0)),
        'stat': int(base.get('stat', 0)),
        'st':   int(base.get('st', 0)),
        'rt':   int(base.get('rt', 0)),
        'prel': 1 if base.get('prel') == 'true' else 0,
    }
    # Nom : peut aussi être dans l'attribut name de <tm> (en plus de base.text)
    name_attr = elem.get('name')
    if name_attr is not None:
        fields['name'] = name_attr.strip()

    _upsert('mopTeam', cid, id_, fields)

    r_elem = _find(elem, 'r')
    if r_elem is not None and r_elem.text:
        _update_link_table('mopTeamMember', cid, id_, 'rid',
                           r_elem.text.strip())


# ─── Point d'entrée principal ─────────────────────────────────────────────────

PROCESSORS = {
    'cmp':         process_competitor,
    'tm':          process_team,
    'cls':         process_class,
    'org':         process_organization,
    'ctrl':        process_control,
    'competition': process_competition,
}


def _competition_is_frozen(cid: int) -> bool:
    """True si la compétition est gelée."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM results_competitionconfig WHERE cid=%s AND frozen=1",
            [cid],
        )
        return cur.fetchone() is not None


def process_mop_xml(cid: int, xml_data: bytes) -> str:
    """Parse et traite un document MOP (MOPComplete ou MOPDiff).

    Gère le namespace MeOS : xmlns="http://www.melin.nu/mop"
    ElementTree préfixe les tags avec {http://www.melin.nu/mop},
    on les strip avant de les dispatcher.

    Le document est traité dans une transaction unique lorsque le moteur
    des tables le permet (InnoDB, créé par ``setup_db``) : toute erreur sur
    un élément connu annule alors l'ensemble et retourne ``ERROR``. Un
    ``ERROR`` est toujours renvoyé après une exception ; ``OK`` n'est jamais
    émis après un échec, conformément au protocole MOP (« Request processed
    successfully »).

    Returns:
        Statut interne : 'OK', 'FROZEN', 'BADXML' ou 'ERROR'.
    """
    try:
        frozen = _competition_is_frozen(cid)
    except Exception:
        logger.exception(
            "process_mop_xml: cid=%s — vérification du gel impossible", cid,
        )
        return 'ERROR'

    if frozen:
        logger.warning("process_mop_xml: cid=%s gelée — écriture refusée", cid)
        return 'FROZEN'

    try:
        root = ET.fromstring(xml_data)
    except ET.ParseError as exc:
        logger.error("process_mop_xml: XML invalide — %s", exc)
        return 'BADXML'

    root_name = _strip_ns(root.tag)

    if root_name not in ('MOPComplete', 'MOPDiff'):
        logger.error("process_mop_xml: racine inconnue '%s' (tag complet: '%s')",
                     root_name, root.tag)
        return 'BADXML'

    count = 0
    preserved = {}
    try:
        with transaction.atomic():
            if root_name == 'MOPComplete':
                preserved = _get_preserved_competition_fields(cid)
                clear_competition(cid)

            for child in root:
                tag       = _strip_ns(child.tag)
                processor = PROCESSORS.get(tag)
                count    += 1
                if processor:
                    processor(cid, child)
                else:
                    logger.debug("process_mop_xml: tag ignoré <%s>", tag)

            if root_name == 'MOPComplete':
                _restore_preserved_competition_fields(cid, preserved)
    except Exception:
        logger.exception(
            "process_mop_xml: cid=%s %s — échec, transaction annulée",
            cid, root_name,
        )
        return 'ERROR'

    logger.info("process_mop_xml: cid=%s %s traité (%d éléments)",
                cid, root_name, count)
    return 'OK'
