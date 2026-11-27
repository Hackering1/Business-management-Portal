from django.test import SimpleTestCase
from .test_pdf_template import _document
from .pdf_template import build_template_pdf

class CommercialQuotationTests(SimpleTestCase):
    def test_quotation_and_other_documents_render(self):
        doc = _document()
        doc.subject = 'Materials & services'
        for kind in ('quotation', 'invoice', 'purchase_order'):
            with self.subTest(kind=kind):
                self.assertTrue(build_template_pdf(doc, kind).startswith(b'%PDF'))

    def test_many_items(self):
        doc = _document()
        doc.items.rows *= 80
        self.assertTrue(build_template_pdf(doc, 'quotation').startswith(b'%PDF'))
