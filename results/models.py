# Modèles Django mappés sur la base de données MeOS (tables mop*)
# managed = False : Django ne touche pas au schéma, MeOS en reste propriétaire.
# Les tables ont des clés primaires composites (cid, id) — voire
# (cid, id, leg, ord) pour les tables de liaison — représentées par
# models.CompositePrimaryKey (Django 5.2+). L'admin Django ne supportant
# pas les PK composites, ces modèles ne sont pas enregistrés (voir admin.py).

from django.db import models
from django.utils.translation import gettext, gettext_lazy, pgettext, pgettext_lazy


# ─── Codes statut MeOS ─────────────────────────────────────────────
STAT_UNKNOWN = 0
STAT_OK      = 1
STAT_NT      = 2
STAT_MP      = 3
STAT_DNF     = 4
STAT_DQ      = 5
STAT_OT      = 6
STAT_OCC     = 15   # Out-of-competition (v3.7)
STAT_DNS     = 20
STAT_CANCEL  = 21
STAT_NP      = 99

# Libellés de statut : valeurs FR source, traduites à l'accès via
# pgettext(contexte « mopstatus ») — le contexte évite la collision avec le
# catalogue Django core (ex. msgid « PM » → « Après-midi » dans django/fr).
# La traduction est lazy-free : les valeurs restent de vrais str (JSON sûr).
STATUS_LABELS = {
    STAT_UNKNOWN: ('Inconnu',         'info'),
    STAT_OK:      ('OK',              'success'),
    STAT_NT:      ('No Timing',       'info'),
    STAT_MP:      ('PM',              'danger'),
    STAT_DNF:     ('Abandon',         'warning'),
    STAT_DQ:      ('DSQ',             'danger'),
    STAT_OT:      ('H.T.',            'warning'),
    STAT_OCC:     ('Hors compét.',    'info'),
    STAT_DNS:     ('Non partant',     'secondary'),
    STAT_CANCEL:  ('Cancel',          'info'),
    STAT_NP:      ('Non participant', 'secondary'),
}

# Marqueurs d'extraction i18n — JAMAIS évalués (lazy) : xgettext exige des
# appels littéraux pour générer les .po, impossible depuis les valeurs de
# STATUS_LABELS (variables). Tout ajout/renommage dans STATUS_LABELS doit être
# répercuté ici (mêmes msgids + contexte « mopstatus »).
_STATUS_LABEL_MSGIDS = (
    pgettext_lazy('mopstatus', 'Inconnu'),
    pgettext_lazy('mopstatus', 'OK'),
    pgettext_lazy('mopstatus', 'No Timing'),
    pgettext_lazy('mopstatus', 'PM'),
    pgettext_lazy('mopstatus', 'Abandon'),
    pgettext_lazy('mopstatus', 'DSQ'),
    pgettext_lazy('mopstatus', 'H.T.'),
    pgettext_lazy('mopstatus', 'Hors compét.'),
    pgettext_lazy('mopstatus', 'Non partant'),
    pgettext_lazy('mopstatus', 'Cancel'),
    pgettext_lazy('mopstatus', 'Non participant'),
)


class Mopcompetition(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id')
    cid       = models.IntegerField()
    id        = models.IntegerField()
    name      = models.CharField(verbose_name=gettext_lazy("compétition"), max_length=64)
    date      = models.DateField(verbose_name=gettext_lazy("Date"))
    organizer = models.CharField(verbose_name=gettext_lazy("organisateur"), max_length=64)
    homepage  = models.CharField(verbose_name=gettext_lazy("page d'accueil"), max_length=128)
    livelox   = models.CharField(max_length=128, blank=True)
    logo      = models.CharField(max_length=128, blank=True)
    zerotime  = models.CharField(max_length=16, blank=True, default='')

    class Meta:
        managed         = False
        db_table        = 'mopCompetition'
        verbose_name        = gettext_lazy("compétition")
        verbose_name_plural = gettext_lazy("compétitions")
        ordering = ['-date']

    def __str__(self):
        return self.name


class Mopclass(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id')
    cid  = models.IntegerField()
    id   = models.IntegerField()
    name = models.CharField(verbose_name='category', max_length=64)
    ord  = models.IntegerField()
    # Course au score (rogaining) : attributs MOP <cls usescore="true" tlimit="…">
    usescore = models.BooleanField(
        default=False,
        help_text="Course au score (MOP usescore=\"true\") : classement par points",
    )
    tlimit   = models.IntegerField(
        default=0,
        help_text="Limite de temps de la catégorie (dixièmes de seconde, MOP tlimit) ; 0 = aucune",
    )

    class Meta:
        managed         = False
        db_table        = 'mopClass'
        ordering = ['ord', 'name']

    def __str__(self):
        return self.name


class Moporganization(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id')
    cid  = models.IntegerField()
    id   = models.IntegerField()
    name = models.CharField(max_length=64)
    nat  = models.CharField(
        max_length=8, blank=True, default='',
        verbose_name=gettext_lazy("nationalité"),
        help_text="Code nationalité MOP de l'organisation (ex. SWE)",
    )

    class Meta:
        managed         = False
        db_table        = 'mopOrganization'
        ordering = ['name']

    def __str__(self):
        return self.name


class Mopcompetitor(models.Model):
    """
    st  = heure départ (secondes depuis minuit)
    rt  = temps de course (secondes ; -1 si non classé)
    it  = heure arrivée (secondes depuis minuit)
    org = id mopOrganization
    cls = id mopClass
    """
    pk = models.CompositePrimaryKey('cid', 'id')
    cid   = models.IntegerField()
    id    = models.IntegerField()
    name  = models.CharField(max_length=64)
    card  = models.CharField(max_length=32, blank=True, default='')
    bib   = models.CharField(max_length=32, blank=True, default='')
    org   = models.IntegerField()
    cls   = models.IntegerField()
    stat  = models.IntegerField()
    st    = models.IntegerField()
    rt    = models.IntegerField()
    tstat = models.IntegerField()
    it    = models.IntegerField()
    prel  = models.BooleanField(
        default=False,
        help_text="Résultat préliminaire MOP (arrivé, carte pas encore lue à la GEC)",
    )
    nat   = models.CharField(
        max_length=8, blank=True, default='',
        verbose_name=gettext_lazy("nationalité"),
        help_text="Code nationalité MOP transmis par MeOS (ex. SWE)",
    )
    competing = models.BooleanField(
        default=False,
        help_text="A pointé mais pas encore arrivé (MOP competing attribute)",
    )
    # Course au score : score/pénalité remontés par le MOP (attributs
    # score="…" penalty="…" sur <base>) — NULL = non envoyé par le MOP.
    score   = models.IntegerField(null=True, blank=True, default=None)
    penalty = models.IntegerField(null=True, blank=True, default=None)

    class Meta:
        managed         = False
        db_table        = 'mopCompetitor'

    def __str__(self):
        return self.name

    @property
    def is_ok(self):
        return self.stat == STAT_OK and self.rt > 0

    @property
    def status_label(self):
        # Traduction à la demande (request-time) : renvoie un str réel,
        # sérialisable tel quel dans les payloads JSON des API /live/.
        return pgettext('mopstatus', STATUS_LABELS.get(self.stat, ('?', 'secondary'))[0])

    @property
    def status_badge(self):
        return STATUS_LABELS.get(self.stat, ('?', 'secondary'))[1]


class Mopcontrol(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id')
    cid  = models.IntegerField()
    id   = models.IntegerField()
    name = models.CharField(max_length=64)

    class Meta:
        managed         = False
        db_table        = 'mopControl'

    def __str__(self):
        return self.name


class Mopclasscontrol(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id', 'leg', 'ord')
    cid  = models.IntegerField()
    id   = models.IntegerField()
    leg  = models.IntegerField()
    ord  = models.IntegerField()
    ctrl = models.IntegerField()

    class Meta:
        managed         = False
        db_table        = 'mopClassControl'
        ordering        = ['ord']


class Mopradio(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id', 'ctrl')
    cid  = models.IntegerField()
    id   = models.IntegerField()
    ctrl = models.IntegerField()
    rt   = models.IntegerField()

    class Meta:
        managed         = False
        db_table        = 'mopRadio'
        ordering        = ['id', 'rt']


class Mopteam(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id')
    cid  = models.IntegerField()
    id   = models.IntegerField()
    name = models.CharField(max_length=64)
    org  = models.IntegerField()
    cls  = models.IntegerField()
    stat = models.IntegerField()
    st   = models.IntegerField()
    rt   = models.IntegerField()
    prel = models.BooleanField(
        default=False,
        help_text="Résultat préliminaire MOP (arrivée radio, carte pas encore lue à la GEC)",
    )

    class Meta:
        managed         = False
        db_table        = 'mopTeam'


class Mopteammember(models.Model):
    pk = models.CompositePrimaryKey('cid', 'id', 'leg', 'ord')
    cid = models.IntegerField()
    id  = models.IntegerField()
    leg = models.IntegerField()
    ord = models.IntegerField()
    rid = models.IntegerField()

    class Meta:
        managed         = False
        db_table        = 'mopTeamMember'


class CompetitionConfig(models.Model):
    """Paramètres de gestion d'une compétition (gel, visibilité, suppression).

    Table Django-managed séparée des tables mop* (managed=False).
    cid fait référence à Mopcompetition.cid mais sans contrainte FK
    (les tables mop* ne sont pas gérées par Django).

    api_key : clé API unique générée à la création d'une course depuis le site.
    Utilisée comme « Password » dans MeOS ; identifie seule la compétition
    (le numéro de compétition peut rester vide). NULL = clé non générée
    (course créée par MeOS, authentification via le mot de passe global).
    manage_token : secret du lien privé de gestion de la course.
    """
    cid       = models.IntegerField(primary_key=True, db_column='cid')
    frozen    = models.BooleanField(
        default=False,
        verbose_name=gettext_lazy("gelée"),
        help_text=gettext_lazy("Bloque l'écrasement des données MOP (MOPComplete/UPDATE refusés)"),
    )
    visible   = models.BooleanField(
        default=True,
        verbose_name=gettext_lazy("visible"),
        help_text=gettext_lazy("Afficher cette compétition dans la liste publique"),
    )
    deleted   = models.BooleanField(
        default=False,
        verbose_name=gettext_lazy("à effacer"),
        help_text=gettext_lazy("Marquer comme supprimée (masquée de la liste publique)"),
    )
    api_key = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        verbose_name=gettext_lazy("clé API MeOS"),
        help_text=gettext_lazy("« Password » MeOS unique à cette compétition (NULL = mot de passe global)"),
    )
    manage_token = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        verbose_name=gettext_lazy("jeton de gestion"),
        help_text=gettext_lazy("Secret du lien privé de gestion de la course"),
    )
    ochecklist_token = models.CharField(
        max_length=64,
        unique=True,
        null=True,
        blank=True,
        verbose_name=gettext_lazy("jeton O'checklist"),
        help_text=gettext_lazy(
            "Secret de la page et de l'URL d'envoi O'checklist de cette course"
        ),
    )
    ochecklist_code = models.CharField(
        max_length=12,
        unique=True,
        null=True,
        blank=True,
        verbose_name=gettext_lazy("code O'checklist"),
        help_text=gettext_lazy(
            "Code court de l'URL d'envoi, à saisir dans l'application Android"
        ),
    )
    score_race = models.BooleanField(
        default=False,
        verbose_name=gettext_lazy("course au score"),
        help_text=gettext_lazy(
            "Classer les coureurs par points puis par temps en cas d'égalité. "
            "Repli uniquement : si le MOP envoie usescore=\"true\" sur une catégorie, "
            "c'est cette valeur qui fait foi."
        ),
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        null=True,
        blank=True,
        verbose_name=gettext_lazy("créée le"),
    )

    class Meta:
        managed         = True
        db_table        = 'results_competitionconfig'
        verbose_name        = gettext_lazy("configuration compétition")
        verbose_name_plural = gettext_lazy("configurations compétitions")

    @property
    def has_api_key(self):
        """True si une clé API unique a été générée pour cette course."""
        return bool(self.api_key)

    def __str__(self):
        flags = []
        if self.frozen:
            flags.append(gettext("gelée"))
        if self.deleted:
            flags.append(gettext("supprimée"))
        elif not self.visible:
            flags.append(gettext("masquée"))
        suffix = f" [{', '.join(flags)}]" if flags else ''
        return f"{self.cid}{suffix}"


class MeosTutorial(models.Model):
    title = models.CharField(max_length=256)
    text  = models.TextField()

    class Meta:
        verbose_name_plural = 'Markdown content'

    def __str__(self):
        return self.title


# ─── Utilitaire ─────────────────────────────────────────────────────

def format_time(time_with_ms: int) -> str:
    """Format time from seconds with 1/10 precision.

    Args:
        time_with_ms: Time in units of 1/10 seconds
        (e.g., 36615 for 10h0m6.5s). May be negative when a timing
        device is mis-synchronized — the value is then prefixed with '-'.

    Returns:
        Formatted time string in the format "HH:MM:SS.d", "MM:SS.d",
        "HH:MM:SS", or "MM:SS", prefixed with '-' when negative.
    """
    time_with_ms = int(time_with_ms)  # coerce float → int
    sign = '-' if time_with_ms < 0 else ''
    time_with_ms = abs(time_with_ms)

    tenths = time_with_ms % 10
    total_seconds = time_with_ms // 10
    hours, remaining_seconds = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remaining_seconds, 60)

    if hours > 0:
        time_str = f"{hours}:{minutes:02d}:{seconds:02d}"
    else:
        time_str = f"{minutes:02d}:{seconds:02d}"
    if tenths != 0:
        time_str += f".{tenths}"

    return sign + time_str
