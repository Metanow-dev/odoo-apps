"""The printed fiscal document is efis's own PDF (decided 3 Dec 2026). Mocked ORM and HTTP."""

import io
import unittest
from types import SimpleNamespace

import fake_odoo
import support
from metanow_fiscalization.efis import outcome
from metanow_fiscalization.efis.client import EfisClient
from metanow_fiscalization.models.account_move_receipt import AccountMoveReceipt
from metanow_fiscalization.models.ir_actions_report import IrActionsReport
from metanow_fiscalization.models.account_move import AccountMove as AlbaniaMove
from test_account_move import company, environment
from test_inbound import _PdfAnswer
import test_kosovo_invoice

PDF = b"%PDF-1.7 efis"


class Move(AccountMoveReceipt, AlbaniaMove):
    pass


def invoice(env, owner, **overrides):
    values = dict(id=42, name="INV/2026/00001", move_type="out_invoice", company_id=owner, state="posted")
    values.update(overrides)
    return Move(env, **values)


def numbered(env, owner, **overrides):
    values = dict(metanow_fiscal_state=outcome.REGISTERED, metanow_fiscal_document_id="d-1",
                  metanow_fiscal_security_code=support.SECURITY_CODE)
    values.update(overrides)
    return invoice(env, owner, **values)


def pdf_company(env, answers):
    seen = []
    queue = list(answers)

    def opener(request, data=None, timeout=None):
        seen.append(request.full_url)
        answer = queue.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    owner = company(env)
    owner._metanow_fiscal_client = lambda authenticated=True: EfisClient(
        "https://efis.example.invalid", credential="c-1", tenant="t-1", opener=opener)
    return owner, seen


class _Odoo:
    """What Odoo's ir.actions.report does, recorded: it renders its own layout for these ids."""

    def _get_report(self, report_ref):
        return self.report

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        self.rendered = list(res_ids or [])
        return {res_id: {"stream": io.BytesIO(b"odoo"), "attachment": None} for res_id in res_ids}


class Report(IrActionsReport, _Odoo, fake_odoo.Model):
    pass


def report(env, moves, name="account.report_invoice", model="account.move"):
    env.models["account.move"] = SimpleNamespace(browse=lambda ids: [moves[i] for i in ids])
    record = Report(env)
    record.report = SimpleNamespace(model=model, report_name=name, is_invoice_report=name.startswith("account.report_invoice"))
    return record


class InvoicePdfTests(unittest.TestCase):
    def test_an_invoice_efis_numbered_prints_as_efis_pdf(self):
        env = environment()
        owner, seen = pdf_company(env, [_PdfAnswer(PDF)])
        invoice = numbered(env, owner)
        streams = report(env, {42: invoice})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
        self.assertEqual(streams[42]["stream"].getvalue(), PDF)
        self.assertEqual(seen, ["https://efis.example.invalid/v1/documents/d-1/pdf"])

    def test_other_records_are_printed_by_odoo_beside_them(self):
        env = environment()
        owner, _ = pdf_company(env, [_PdfAnswer(PDF)])
        printer = report(env, {42: numbered(env, owner), 43: invoice(env, owner, id=43, state="draft")})
        streams = printer._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [43, 42])
        self.assertEqual(list(streams), [43, 42])
        self.assertEqual(printer.rendered, [43])
        self.assertEqual(streams[43]["stream"].getvalue(), b"odoo")

    def test_a_fiscal_invoice_efis_has_not_numbered_is_not_printed_in_odoos_layout(self):
        env = environment()
        owner, seen = pdf_company(env, [])
        queued = numbered(env, owner, metanow_fiscal_state=outcome.TO_SEND, metanow_fiscal_document_id=False)
        with self.assertRaises(fake_odoo.UserError):
            report(env, {42: queued})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
        self.assertEqual(seen, [])

    def test_an_invoice_the_authority_refused_is_not_printed(self):
        env = environment()
        owner, _ = pdf_company(env, [])
        rejected = numbered(env, owner, metanow_fiscal_state=outcome.REJECTED)
        with self.assertRaises(fake_odoo.UserError):
            report(env, {42: rejected})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])

    def test_efis_not_answering_is_said_and_nothing_else_is_printed(self):
        env = environment()
        owner, _ = pdf_company(env, [OSError("refused")])
        with self.assertRaises(fake_odoo.UserError):
            report(env, {42: numbered(env, owner)})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])

    def test_another_report_is_left_to_odoo(self):
        env = environment()
        owner, seen = pdf_company(env, [])
        printer = report(env, {42: numbered(env, owner)}, name="account.report_payment_receipt")
        streams = printer._render_qweb_pdf_prepare_streams("account.action_report_payment_receipt", {}, [42])
        self.assertEqual(streams[42]["stream"].getvalue(), b"odoo")
        self.assertEqual(seen, [])

    def test_a_company_without_efis_prints_as_before(self):
        env = environment()
        owner, seen = pdf_company(env, [])
        owner.metanow_fiscal_enabled = False
        printer = report(env, {42: numbered(env, owner)})
        self.assertEqual(printer._render_qweb_pdf_prepare_streams("r", {}, [42])[42]["stream"].getvalue(), b"odoo")
        self.assertEqual(seen, [])

    def test_a_kosovo_receipt_keeps_its_block_in_odoos_layout(self):
        # Until efis serves the receipt's own layout from /v1/documents/{id}/pdf.
        env = environment()
        owner = test_kosovo_invoice.company(env)
        receipt = test_kosovo_invoice.fiscalised(env, owner, state="posted")
        self.assertFalse(receipt._metanow_fiscal_prints_with_efis())
        self.assertIsNone(receipt._metanow_fiscal_print_refusal())


if __name__ == "__main__":
    unittest.main()
