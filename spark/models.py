import datetime

from django.db import models
from django.utils.translation import gettext_lazy as _

from api.models import Country, Region

# Stage tables: one per Fabric go_spark view, emptied after each pull.
# Types at their largest size (TextField, DecimalField(38, 18)) so no Fabric value is cut off.


class FctAgreementStage(models.Model):
    agreement_id = models.TextField()
    classification = models.TextField(null=True, blank=True)
    status = models.TextField(null=True, blank=True)
    workflow_status = models.TextField(null=True, blank=True)
    default_agreement_line_effective_date = models.DateField(null=True, blank=True)
    default_agreement_line_expiration_date = models.DateField(null=True, blank=True)
    managing_business_unit_organizational_unit = models.TextField(null=True, blank=True)
    currency_code = models.TextField(null=True, blank=True)
    vendor = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.agreement_id


class DimAgreementLineStage(models.Model):
    agreement_line_id = models.TextField()
    agreement_id = models.TextField()
    product = models.TextField(null=True, blank=True)
    product_category = models.TextField(null=True, blank=True)
    price_per_unit = models.DecimalField(max_digits=38, decimal_places=18, null=True, blank=True)
    unit_of_measure = models.TextField(null=True, blank=True)
    delivery_term = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.agreement_line_id


class DimProductStage(models.Model):
    code = models.TextField()
    name = models.TextField(null=True, blank=True)
    type = models.TextField(null=True, blank=True)
    product_category = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.code


class DimProductCategoryStage(models.Model):
    category_code = models.TextField()
    name = models.TextField(null=True, blank=True)
    level = models.BigIntegerField(null=True, blank=True)

    def __str__(self):
        return self.category_code


class ProductCategoryHierarchyStage(models.Model):
    product_category = models.TextField()
    level_3_product_category = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.product_category


class DimVendorStage(models.Model):
    code = models.TextField()
    name = models.TextField(null=True, blank=True)

    def __str__(self):
        return self.code


class DimVendorPhysicalAddressStage(models.Model):
    vendor_code = models.TextField()
    country = models.TextField(null=True, blank=True)
    valid_from = models.DateTimeField(null=True, blank=True)
    valid_to = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.vendor_code


class FrameworkAgreementLine(models.Model):
    """One row per framework agreement line, built from the Fabric stage tables."""

    LIVE_WORKFLOW_STATUS = "Approved"
    LIVE_STATUS = "Effective"
    # Shown to IFRC users only (spark.permissions.is_spark_ifrc_user), in the API and the admin
    IFRC_ONLY_FIELDS = ("supplier", "unit_price", "currency", "shipping_from_country")

    class Coverage(models.TextChoices):
        GLOBAL = "Global", _("Global")
        REGIONAL = "Regional", _("Regional")
        LOCAL = "Local", _("Local")

    class GoodsService(models.TextChoices):
        GOODS = "Goods", _("Goods")
        SERVICES = "Services", _("Services")

    agreement_id = models.TextField(verbose_name=_("agreement id"), db_index=True)
    agreement_line_id = models.TextField(verbose_name=_("agreement line id"), unique=True)

    status = models.TextField(verbose_name=_("status"), null=True, blank=True)
    workflow_status = models.TextField(verbose_name=_("workflow status"), null=True, blank=True)
    start_date = models.DateField(verbose_name=_("start date"), null=True, blank=True)
    end_date = models.DateField(verbose_name=_("end date"), null=True, blank=True)

    owner = models.TextField(verbose_name=_("owner"))
    coverage = models.TextField(verbose_name=_("coverage"), choices=Coverage.choices, null=True, blank=True)
    region_countries_covered = models.TextField(verbose_name=_("region / countries covered"), null=True, blank=True)
    country = models.ForeignKey(
        Country, verbose_name=_("country"), null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    region = models.ForeignKey(
        Region, verbose_name=_("region"), null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    goods_service = models.TextField(verbose_name=_("goods / service"), choices=GoodsService.choices, null=True, blank=True)
    item_code = models.TextField(verbose_name=_("item code"), null=True, blank=True)
    item_name = models.TextField(verbose_name=_("item name"), null=True, blank=True)
    product_type = models.TextField(verbose_name=_("product type"), null=True, blank=True)
    description = models.TextField(verbose_name=_("description"), null=True, blank=True)
    item_category = models.TextField(verbose_name=_("item category"), null=True, blank=True)
    item_category_code = models.TextField(verbose_name=_("item category code"), null=True, blank=True)
    item_sub_category = models.TextField(verbose_name=_("item sub category"), null=True, blank=True)
    item_sub_category_code = models.TextField(verbose_name=_("item sub category code"), null=True, blank=True)
    unit_price = models.DecimalField(verbose_name=_("unit price"), max_digits=38, decimal_places=18, null=True, blank=True)
    unit_of_measure = models.TextField(verbose_name=_("unit of measure"), null=True, blank=True)
    currency = models.TextField(verbose_name=_("currency"), null=True, blank=True)
    shipping_from_country = models.TextField(verbose_name=_("shipping from country"), null=True, blank=True)
    incoterm = models.TextField(verbose_name=_("incoterm"), null=True, blank=True)
    supplier = models.TextField(verbose_name=_("supplier"), null=True, blank=True)

    # TODO(susilnem): Time of the successful pull, shown as "last updated"
    synced_at = models.DateTimeField(verbose_name=_("synced at"))

    class Meta:
        verbose_name = _("framework agreement line")
        verbose_name_plural = _("framework agreement lines")
        ordering = ("agreement_id", "agreement_line_id")

    def __str__(self):
        return f"{self.agreement_id} - {self.agreement_line_id}"

    @classmethod
    def live(cls, today: datetime.date) -> models.QuerySet["FrameworkAgreementLine"]:
        """Client rule: only live agreements are shown."""
        return cls.objects.filter(
            workflow_status=cls.LIVE_WORKFLOW_STATUS,
            status=cls.LIVE_STATUS,
            start_date__lte=today,
        ).filter(models.Q(end_date__isnull=True) | models.Q(end_date__gte=today))
