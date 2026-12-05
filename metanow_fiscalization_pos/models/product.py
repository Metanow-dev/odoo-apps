from odoo import api, fields, models
from odoo.addons.metanow_fiscalization.efis import profile as efis_profile

from . import mapping

# One of the codes efis's country profile lists under extension.lines.category: the authority's
# goods and services categories. A product's own code wins over its category's, and a category
# inherits from its parent, so a taxpayer maps a tree once and overrides a product where the
# tree does not fit. Nothing is defaulted: an unmapped product refuses the sale before it is
# issued, because a receipt line states the category the authority expects or it is not issued.
FIELD = "metanow_fiscal_xk_category"


class ProductCategory(models.Model):
    _inherit = "product.category"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    metanow_fiscal_xk_category = fields.Char(
        string="ATK category",
        help="The category code from efis's Kosovo country profile; a child category inherits it.",
    )

    @api.constrains(FIELD)
    def _check_metanow_fiscal_xk_category(self):
        mapping.check(self, FIELD, efis_profile.CATEGORIES)

    def _metanow_fiscal_xk_category_code(self):
        """This category's code, or the nearest parent's. None when none of them is mapped."""
        self.ensure_one()
        category = self
        seen = set()
        while category and category.id not in seen:
            seen.add(category.id)
            code = (category.metanow_fiscal_xk_category or "").strip()
            if code:
                return code
            category = category.parent_id
        return None


class ProductTemplate(models.Model):
    _inherit = "product.template"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    metanow_fiscal_xk_category = fields.Char(
        string="ATK category",
        help="Empty means the product category's code.",
    )

    @api.constrains(FIELD)
    def _check_metanow_fiscal_xk_category(self):
        mapping.check(self, FIELD, efis_profile.CATEGORIES)


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _metanow_fiscal_xk_category_code(self):
        """The authority's category for this product: its own, else its category tree's."""
        self.ensure_one()
        own = (self.product_tmpl_id.metanow_fiscal_xk_category or "").strip()
        if own:
            return own
        if self.categ_id:
            return self.categ_id._metanow_fiscal_xk_category_code()
        return None
