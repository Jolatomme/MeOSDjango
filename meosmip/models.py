from django.db import models
from django.utils.translation import gettext_lazy


class MipRaceConfig(models.Model):
    """Configuration MIP propre à une course.

    ``cid`` référence ``mopCompetition.cid`` sans contrainte FK : les tables
    mop* restent gérées par MeOS. La ligne est créée à la demande.
    """

    cid = models.IntegerField(
        primary_key=True,
        db_column='cid',
        verbose_name=gettext_lazy("compétition"),
    )
    relay_dns = models.BooleanField(
        default=False,
        verbose_name=gettext_lazy("relayer les DNS"),
        help_text=gettext_lazy(
            "Relayer les statuts DNS de l'atelier de départ vers MeOS"
        ),
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name=gettext_lazy("créée le"),
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name=gettext_lazy("mise à jour le"),
    )

    class Meta:
        managed = True
        db_table = 'meosmip_raceconfig'
        verbose_name = gettext_lazy("configuration MIP")
        verbose_name_plural = gettext_lazy("configurations MIP")

    def __str__(self):
        return f"MIP {self.cid}"


class MipUpdate(models.Model):
    """File d'attente des mises à jour lues par MeOS via MIP.

    Chaque ligne est une modification élémentaire (puce ou statut) destinée
    à un concurrent MeOS. ``id`` sert de curseur ``lastid`` au client MIP.
    """

    KIND_CARD = 'card'
    KIND_STATUS = 'status'
    KIND_CHOICES = [
        (KIND_CARD, gettext_lazy("puce")),
        (KIND_STATUS, gettext_lazy("statut")),
    ]

    cid = models.IntegerField(db_index=True, verbose_name=gettext_lazy("compétition"))
    competitor_id = models.IntegerField(verbose_name=gettext_lazy("concurrent MeOS"))
    kind = models.CharField(
        max_length=8,
        choices=KIND_CHOICES,
        verbose_name=gettext_lazy("type"),
    )
    card = models.CharField(
        max_length=32,
        blank=True,
        default='',
        verbose_name=gettext_lazy("puce"),
    )
    status = models.CharField(
        max_length=2,
        blank=True,
        default='',
        verbose_name=gettext_lazy("statut"),
    )
    name = models.CharField(
        max_length=100,
        blank=True,
        default='',
        verbose_name=gettext_lazy("nom MeOS"),
    )
    source_report_id = models.IntegerField(
        null=True,
        blank=True,
        verbose_name=gettext_lazy("rapport O'checklist"),
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name=gettext_lazy("créée le"),
    )
    delivered_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        verbose_name=gettext_lazy("livrée le"),
    )

    class Meta:
        managed = True
        db_table = 'meosmip_update'
        ordering = ['id']
        verbose_name = gettext_lazy("mise à jour MIP")
        verbose_name_plural = gettext_lazy("mises à jour MIP")
        indexes = [
            models.Index(
                fields=['cid', 'id'],
                name='meosmip_update_cursor_idx',
            ),
        ]

    def __str__(self):
        target = self.card if self.kind == self.KIND_CARD else self.status
        return f"{self.kind} {target} → {self.name or self.competitor_id}"
