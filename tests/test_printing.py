"""The printed fiscal document is efis's own PDF (decided 3 Dec 2026). Mocked ORM and HTTP."""

import io
import unittest
from types import SimpleNamespace

import fake_odoo
import support
from metanow_fiscalization.efis import kosovo, outcome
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

    # efis MR !76: /v1/documents/{id}/pdf answers a Kosovo document in the Kosovo receipt layout,
    # so an invoice issued as a receipt prints as efis's PDF once efis says it may be printed.

    def _kosovo(self, answers=(), **overrides):
        env = environment()
        seen = []
        queue = list(answers)

        def opener(request, data=None, timeout=None):
            seen.append(request.full_url)
            return queue.pop(0)

        owner = test_kosovo_invoice.company(env, opener=opener)
        receipt = test_kosovo_invoice.fiscalised(env, owner, **overrides)
        return env, receipt, seen

    def test_a_fiscalised_kosovo_receipt_prints_as_efis_pdf(self):
        for verdict in (kosovo.FISCALISED, kosovo.OFFLINE):
            with self.subTest(verdict=verdict):
                env, receipt, seen = self._kosovo([_PdfAnswer(PDF)], metanow_fiscal_xk_verdict=verdict)
                self.assertTrue(receipt._metanow_fiscal_prints_with_efis())
                self.assertIsNone(receipt._metanow_fiscal_print_refusal())
                streams = report(env, {42: receipt})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
                self.assertEqual(streams[42]["stream"].getvalue(), PDF)
                self.assertEqual(seen, ["https://efis.example.invalid/v1/documents/d-17/pdf"])

    def test_a_kosovo_receipt_waiting_for_the_answer_is_not_printed(self):
        for overrides in (dict(metanow_fiscal_xk_verdict=kosovo.WAIT), dict(metanow_fiscal_xk_verdict=False),
                          dict(metanow_fiscal_state=outcome.TO_SEND, metanow_fiscal_document_id=False)):
            with self.subTest(**overrides):
                env, receipt, seen = self._kosovo(**overrides)
                self.assertFalse(receipt._metanow_fiscal_prints_with_efis())
                self.assertIsNotNone(receipt._metanow_fiscal_print_refusal())
                with self.assertRaises(fake_odoo.UserError):
                    report(env, {42: receipt})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
                self.assertEqual(seen, [])

    def test_a_kosovo_receipt_the_authority_refused_is_not_printed(self):
        env, receipt, seen = self._kosovo(metanow_fiscal_xk_verdict=kosovo.REFUSED, metanow_fiscal_state=outcome.REJECTED)
        self.assertFalse(receipt._metanow_fiscal_prints_with_efis())
        self.assertIn("refused", receipt._metanow_fiscal_print_refusal())
        with self.assertRaises(fake_odoo.UserError):
            report(env, {42: receipt})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
        self.assertEqual(seen, [])

    def test_efis_unable_to_print_a_kosovo_receipt_yet_is_said_plainly_and_nothing_else_prints(self):
        # efis answers 409 receipt_render_unavailable for a Kosovo document until the official ATK
        # logo arrives with the certification documents (deliberate). Print and Send say so in a
        # sentence, with efis's code, and never fall back to Odoo's layout.
        unavailable = (409, {"code": "receipt_render_unavailable", "retryable": False, "authorityCode": None,
                             "detail": "the ATK logo is not installed."})
        env = environment()
        owner = test_kosovo_invoice.company(env, opener=support.FakeOpener(unavailable))
        receipt = test_kosovo_invoice.fiscalised(env, owner, metanow_fiscal_xk_verdict=kosovo.FISCALISED)
        printer = report(env, {42: receipt})
        with self.assertRaises(fake_odoo.UserError) as raised:
            printer._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
        message = str(raised.exception)
        self.assertIn("efis cannot print this Kosovo document yet", message)
        self.assertIn("receipt_render_unavailable", message)
        self.assertFalse(hasattr(printer, "rendered"), "Odoo's layout was rendered in its place")

    def test_other_refusals_of_a_kosovo_pdf_are_said_in_a_sentence(self):
        for code, words in (("receipt_not_printed", "waiting for the authority's answer"),
                            ("receipt_refused", "the authority refused this receipt"),
                            ("internal_error", "efis did not return the receipt's PDF")):
            with self.subTest(code=code):
                env = environment()
                answer = (409 if code != "internal_error" else 500,
                          {"code": code, "retryable": False, "authorityCode": None})
                owner = test_kosovo_invoice.company(env, opener=support.FakeOpener(answer))
                receipt = test_kosovo_invoice.fiscalised(env, owner, metanow_fiscal_xk_verdict=kosovo.OFFLINE)
                with self.assertRaises(fake_odoo.UserError) as raised:
                    receipt._metanow_fiscal_efis_pdf()
                self.assertIn(words, str(raised.exception))
                self.assertIn(code, str(raised.exception))

    def test_a_kosovo_invoice_efis_refused_before_numbering_prints_in_odoos_layout(self):
        # As in Albania: no fiscal document exists, the invoice goes back to draft.
        env, receipt, seen = self._kosovo(metanow_fiscal_state=outcome.REFUSED, metanow_fiscal_document_id=False,
                                          metanow_fiscal_number=False, metanow_fiscal_security_code=False)
        self.assertIsNone(receipt._metanow_fiscal_print_refusal())
        streams = report(env, {42: receipt})._render_qweb_pdf_prepare_streams("account.account_invoices", {}, [42])
        self.assertEqual(streams[42]["stream"].getvalue(), b"odoo")
        self.assertEqual(seen, [])

if __name__ == "__main__":
    unittest.main()
