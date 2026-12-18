import django_filters as filters
from django.db.models import Q

from api.models import Country, Region
from spark.models import FrameworkAgreementLine


class FrameworkAgreementLineFilterSet(filters.FilterSet):
    coverage = filters.MultipleChoiceFilter(
        choices=FrameworkAgreementLine.Coverage.choices,
        widget=filters.widgets.CSVWidget,
    )
    goods_service = filters.MultipleChoiceFilter(
        choices=FrameworkAgreementLine.GoodsService.choices,
        widget=filters.widgets.CSVWidget,
    )
    # Regional agreements of the regions (Power BI: Region Name = region / countries covered)
    region = filters.ModelMultipleChoiceFilter(field_name="region", queryset=Region.objects.all())
    country = filters.ModelMultipleChoiceFilter(queryset=Country.objects.all(), method="filter_country")
    # Repeated parameters (?item_category=a&item_category=b): category names can contain commas
    item_category = filters.AllValuesMultipleFilter(field_name="item_category")
    item_sub_category = filters.AllValuesMultipleFilter(field_name="item_sub_category")
    description = filters.AllValuesMultipleFilter(field_name="description")
    incoterm = filters.AllValuesMultipleFilter(field_name="incoterm")

    class Meta:
        model = FrameworkAgreementLine
        fields = ()

    def filter_country(self, queryset, name, value):
        """Agreements usable in the countries: local ones, regional ones of their regions, and global ones."""
        if not value:
            return queryset
        region_ids = {country.region_id for country in value if country.region_id}
        return queryset.filter(
            Q(country__in=value)
            | Q(coverage=FrameworkAgreementLine.Coverage.REGIONAL, region__in=region_ids)
            | Q(coverage=FrameworkAgreementLine.Coverage.GLOBAL)
        )
