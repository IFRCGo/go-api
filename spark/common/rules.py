import dataclasses

from api.models import Country, RegionName

# Product category tree: 1 IFRC, 2 Catalog, 3 Group, 4 Family, 5 Category
GROUP_CATEGORY_LEVEL = 3


def get_item_categories(
    category_code: str | None,
    categories: dict[str, tuple[str | None, int | None]],
    group_codes: dict[str, str | None],
) -> tuple[str | None, str | None]:
    """Item category (the level 3 group) and sub category (the category itself) of a line."""
    if not category_code:
        return None, None
    name, level = categories.get(category_code, (None, None))
    group_code = category_code if level == GROUP_CATEGORY_LEVEL else group_codes.get(category_code)
    group_name = categories.get(group_code, (None, None))[0] if group_code else None
    return group_name, name


@dataclasses.dataclass(frozen=True)
class CountryInfo:
    id: int
    name: str
    region_id: int | None
    region_name: str | None


# Power BI region names, where they differ from GO
REGION_LABELS = {RegionName.MENA: "Middle East and North Africa"}


def get_countries_by_iso2() -> dict[str, CountryInfo]:
    countries = {}
    for row in Country.objects.filter(iso__isnull=False).values("iso", "id", "name", "region_id", "region__name"):
        region_name = None
        if row["region__name"] is not None:
            region = RegionName(row["region__name"])
            region_name = REGION_LABELS.get(region, region.label)
        countries[row["iso"].upper()] = CountryInfo(row["id"], row["name"], row["region_id"], region_name)
    return countries
