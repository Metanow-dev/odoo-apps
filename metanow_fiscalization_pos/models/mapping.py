"""The mapping helpers live in the base module (models/mapping.py), which holds the unit,
category and VAT mappings an invoice needs; the till uses the same ones."""

from odoo.addons.metanow_fiscalization.models.mapping import (  # noqa: F401
    check,
    profile_of,
    receipts_first,
    set_receipts_first,
)
