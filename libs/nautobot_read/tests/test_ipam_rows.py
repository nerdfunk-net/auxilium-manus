"""``list_prefix_rows`` / ``list_ip_address_rows``: whole lists for the datasets."""

from nautobot_read.queries.ipam_rows import list_ip_address_rows, list_prefix_rows


async def test_the_filters_reach_nautobot_and_custom_values_only_when_asked(ctx, nautobot):
    nautobot.list_rows["prefixes"] = []
    calls = []

    async def list_all(root, selection, filters=None, **options):
        calls.append((root, selection, filters, options))
        return []

    nautobot.list_all = list_all

    await list_prefix_rows(ctx, {"prefix": ["10.0.0.0/24"]}, max_items=10)
    await list_ip_address_rows(ctx, {}, max_items=10, custom_fields=True)

    (root, selection, filters, options), (ip_root, ip_selection, _, _) = calls
    assert (root, filters, options) == ("prefixes", {"prefix": ["10.0.0.0/24"]}, {"max_items": 10})
    assert "_custom_field_data" not in selection and "namespace { name }" in selection
    assert ip_root == "ip_addresses" and "_custom_field_data" in ip_selection
