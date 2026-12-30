import django_filters as filters
from django.db.models import Q
from django_filters.widgets import CSVWidget

from api.models import Country, Region
from spark.models import FrameworkAgreementLine


class FrameworkAgreementLineFilterSet(filters.FilterSet):
    coverage = filters.MultipleChoiceFilter(
        choices=FrameworkAgreementLine.Coverage.choices,
        widget=CSVWidget,
        help_text="Coverage values, comma separated",
    )
    # One value only: Goods or Services
    goods_service = filters.ChoiceFilter(choices=FrameworkAgreementLine.GoodsService.choices)
    # Regional agreements of the regions (Power BI: Region Name = region / countries covered)
    region = filters.ModelMultipleChoiceFilter(
        field_name="region",
        queryset=Region.objects.all(),
        widget=CSVWidget,
        help_text="GO region ids, comma separated",
    )
    country = filters.ModelMultipleChoiceFilter(
        queryset=Country.objects.all(),
        method="filter_country",
        widget=CSVWidget,
        help_text="GO country ids, comma separated",
    )

    class Meta:
        model = FrameworkAgreementLine
        # Codes, not names: names can contain commas, which split comma separated (__in) values
        fields = {
            "item_category_code": ("exact", "in"),
            "item_sub_category_code": ("exact", "in"),
            "incoterm": ("exact", "in"),
        }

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
