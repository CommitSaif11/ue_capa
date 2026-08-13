"""Shared band-sorting helpers used by compare_devices.py, compare_report_html.py,
and export_excel.py so band/combo ordering is consistent everywhere a report is
rendered (band values sorted numerically, not lexicographically)."""


def numeric_band_key(value):
    """Sort key for band/section keys: numeric first, then string fallback."""
    try:
        return (0, int(value))
    except (TypeError, ValueError):
        return (1, str(value))


def sort_components_by_band(components):
    """Sort a CA components list by numeric band, in place. Returns the list."""
    if components is not None:
        components.sort(key=lambda c: numeric_band_key(c.get("band")))
    return components


def normalize_combo_components(entry):
    """Sort components/componentsLte/componentsNr in a combo entry by band."""
    if not entry:
        return entry
    if "components" in entry:
        sort_components_by_band(entry["components"])
    if "componentsLte" in entry:
        sort_components_by_band(entry["componentsLte"])
    if "componentsNr" in entry:
        sort_components_by_band(entry["componentsNr"])
    return entry
