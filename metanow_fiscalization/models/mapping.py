"""The one place a configured Kosovo code is checked against efis's country profile.

The base module holds the mappings an invoice needs (units, categories, VAT rates), so a Kosovo
company invoices without the Point of Sale add-on, which uses the same mappings for its till and
adds its payment types. Two kinds of mapping live here, and they are not the same kind of thing.

A fact: the unit of measure, the goods or services category, the VAT rate and the payment type
are the authority's own lists. efis publishes them in the country profile and this module reads
them from there. Not one of those codes is written into this module.

A judgement: *which* Odoo record carries *which* of those codes. Which of the authority's
categories an Odoo product category is, or which of its units an Odoo unit of measure is, is the
taxpayer's own decision and this module cannot make it. So each mapping is a field an
administrator fills, checked against the profile when it is saved, and an unmapped value refuses
the sale before it is issued rather than shipping a guess.
"""

from odoo.exceptions import ValidationError

from ..efis import profile as efis_profile


def receipts_first(company):
    """True when the company's receipts reach the authority before they are printed.

    Asked of the country profile of the efis the company is paired with (its sendBeforePrint
    flag), never of a country written here, so one module serves every country.
    """
    if not company or not company.metanow_fiscal_enabled:
        return False
    profile = company._metanow_fiscal_profile()
    return bool(profile is not None and profile.has_flag(efis_profile.SEND_BEFORE_PRINT))


def set_receipts_first(records):
    """Fill metanow_fiscal_receipts_first on records of any model: the record's own company, the
    company itself for a company, or the company in use."""
    for record in records:
        if record._name == "res.company":
            company = record
        elif "company_id" in record._fields and record.company_id:
            company = record.company_id
        else:
            company = record.env.company
        record.metanow_fiscal_receipts_first = receipts_first(company)


def profile_of(record):
    """The country profile of the record's company, or of the company in use."""
    company = record.env.company
    if "company_id" in record._fields and record.company_id:
        company = record.company_id
    return company._metanow_fiscal_profile()


def check(records, field, published_field):
    """Refuse a configured code the country profile does not publish.

    A company that has not paired with efis yet has no profile to read, so the code is checked
    when the sale is issued instead, where the refusal names the line. Nothing is ever accepted
    *because* no profile could be read: the receipt builder refuses an unknown code either way.

    The refusal names the field by its label in the reader's language, the one Odoo translated
    from the field's `string`, so it reads as the form the person typed the code into (DEV-2585).
    """
    for record in records:
        code = (record[field] or "").strip()
        if not code:
            continue
        profile = profile_of(record)
        if profile is None:
            continue
        published = profile.codes(published_field)
        if code not in published:
            raise ValidationError(
                record.env._("%(label)s: %(code)s is not a code efis publishes.",
                             label=record._fields[field]._description_string(record.env), code=code)
                + (f"\n{', '.join(sorted(published))}" if published else ""))
