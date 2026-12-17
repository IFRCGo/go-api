from django_filters import rest_framework as filters

from spark.models import FrameworkAgreementLine


class CharInFilter(filters.BaseInFilter, filters.CharFilter):
    pass


class FrameworkAgreementLineFilterSet(filters.FilterSet):
    coverage = filters.MultipleChoiceFilter(choices=FrameworkAgreementLine.Coverage.choices)
    region_countries_covered = CharInFilter()
    item_category = CharInFilter()
    item_sub_category = CharInFilter()

    class Meta:
        model = FrameworkAgreementLine
        fields = ()
