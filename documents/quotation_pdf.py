"""Commercial quotation only. Financial amounts are persisted document values."""
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from .branding import draw_portal_stamp, prepared_image, image_buffer
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, Image, KeepTogether
from .pdf_template import HEADER_BG, ROW_RULE, RULE, _fonts, _qty, _pct, amount_in_words, pan_from_gstin


def build_quotation_pdf(document):
    company = document.company
    has_branch = bool(getattr(document, "branch_id", None))
    billing = document.billing_identity if has_branch else {
        "name": company.legal_name or company.name, "address": company.address,
        "email": company.email, "phone": company.phone, "gstin": company.gstin,
    }
    no_gst = has_branch and billing.get("billing_status") == "UNREGISTERED" and not document.tax_total
    prefs = getattr(company, 'document_settings', None)
    regular, bold, rupee = _fonts()
    normal = ParagraphStyle('quote', fontName=regular, fontSize=9.5, leading=13)
    strong = ParagraphStyle('quote-bold', parent=normal, fontName=bold)
    right = ParagraphStyle('quote-right', parent=normal, alignment=TA_RIGHT)
    center = ParagraphStyle('quote-center', parent=strong, alignment=TA_CENTER, fontSize=15, leading=18)
    heading = ParagraphStyle('quote-heading', parent=strong, textColor=colors.HexColor('#172B4D'),
                             spaceBefore=8, spaceAfter=5)
    amount = ParagraphStyle('quote-amount', parent=normal, spaceBefore=5)
    numeric = ParagraphStyle('quote-number', parent=strong, alignment=TA_RIGHT)
    small = ParagraphStyle('quote-small', parent=normal, fontSize=8, leading=10)
    def p(value, style=normal):
        return Paragraph(escape(str(value or '')).replace('\n', '<br/>'), style)
    def lines(values, style=normal):
        return p('\n'.join(str(v) for v in values if v), style)
    def money(value):
        whole, fraction = f'{abs(Decimal(value)):.2f}'.split('.')
        tail, rest = whole[-3:], whole[:-3]
        while rest:
            tail, rest = rest[-2:] + ',' + tail, rest[:-2]
        return ('-' if Decimal(value) < 0 else '') + tail + '.' + fraction
    def image(field, w, h):
        if field:
            try:
                im = prepared_image(field)
                if im is not None:
                    obj = Image(image_buffer(im), width=w, height=h, kind='proportional')
                    obj.wrap(w, h)
                    return obj
            except (OSError, ValueError, TypeError):
                pass
        return ''
    buffer = BytesIO()
    margin = 18 * mm
    width = A4[0] - 2 * margin - 12
    legal = billing["name"]
    footer_text = ' | '.join(v for v in [billing["address"], ('CIN: ' + getattr(prefs, 'quotation_cin', '')) if getattr(prefs, 'quotation_cin', '') else ''] if v)
    footer = lines([footer_text, getattr(prefs, 'footer_text', '') if not has_branch else ''], ParagraphStyle('quote-footer', parent=small, alignment=TA_CENTER))
    _, fh = footer.wrap(width, 1000)
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=8*mm, bottomMargin=max(18*mm, fh+42))
    watermark = prepared_image(getattr(prefs, 'quotation_watermark', None))
    if watermark is not None:
        watermark.putalpha(watermark.getchannel('A').point(lambda a: int(a * .06)))
        watermark = ImageReader(image_buffer(watermark))
    def on_page(canvas, doc):
        if watermark is not None:
            canvas.drawImage(watermark, A4[0]/2-42*mm, A4[1]/2-42*mm, 84*mm, 84*mm, preserveAspectRatio=True, anchor='c', mask='auto')
        for i in range(100):
            canvas.setFillColor(colors.Color(.05 + .65*i/100, .55 + .35*i/100, .78 + .18*i/100))
            canvas.rect(margin+(A4[0]-2*margin)*i/100, fh+31, (A4[0]-2*margin)/100+.2, 3, stroke=0, fill=1)
        footer.drawOn(canvas, margin+6, 25)
        draw_portal_stamp(canvas, doc)
    logo = image(company.logo, 42*mm, 22*mm) if getattr(prefs, 'show_logo', True) else ''
    header = Table([[logo or p(legal, strong), lines([billing["phone"], billing["email"], getattr(prefs, 'quotation_website', '')], right)]], colWidths=[width*.45,width*.55])
    header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
    story = [header, Spacer(1, 3*mm), p('COMMERCIAL QUOTATION', center), Spacer(1, 2*mm)]
    status = getattr(document,'status','')
    if status in ('DRAFT','CANCELLED','REJECTED','EXPIRED'):
        story.append(p(status, center))
    entered_reference = getattr(document, "enquiry_reference_number", "")
    enquiry = getattr(document, "enquiry", None) if not entered_reference else None
    party = document.client
    if getattr(party,'company_id',None)!=getattr(document,'company_id',None):
        raise ValueError('Quotation client belongs to another company')
    recipient = [p('Prepared for', strong), p(party.name, strong)]
    recipient_contact = party.contact_person if party.contact_person.casefold() != party.name.casefold() else ''
    recipient.append(lines([recipient_contact, party.address, getattr(party, "email", ""),
                            "GSTIN: " + party.gstin if getattr(party, "gstin", "") else ""]))
    items = list(document.items.all())
    metadata = [
        lines([f'Quotation No.: {document.document_number}', f'Date: {document.document_date:%d %B %Y}'], right),
    ]
    details = Table([[recipient, metadata]], colWidths=[width*.55, width*.45])
    details.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), HEADER_BG), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 9), ('RIGHTPADDING', (0, 0), (-1, -1), 9),
        ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
    ]))
    story += [details, Spacer(1, 3*mm)]
    subject = getattr(document,'subject','')
    if subject: story.append(p('Subject: '+(subject if subject.lower().startswith('quotation') else 'Quotation for '+subject),strong))
    if entered_reference:
        story.append(p(f"Enquiry Ref No.: {entered_reference}", strong))
    elif enquiry and enquiry.company_id == document.company_id and enquiry.enquiry_number:
        story.append(p(f"Reference: Enquiry No. {enquiry.enquiry_number}", strong))
    story.append(p('Price schedule', heading))
    rows = [[p('No.', strong), p('Item / service description', strong), p('Qty', numeric),
             p('Unit', strong), p(f'Rate ({rupee})', numeric), p(f'Amount ({rupee})' if no_gst else f'Amount ({rupee})\nexcl. GST', numeric)]]
    for i,item in enumerate(items,1):
        details=[item.description]
        if getattr(prefs,'show_hsn_sac',True) and item.hsn_sac: details.append('HSN/SAC: '+item.hsn_sac)
        if getattr(item,'discount_percent',0): details.append('Discount: '+_pct(item.discount_percent))
        if not no_gst and getattr(prefs,'show_gst_breakdown',True): details.append('GST: '+_pct(item.gst_rate))
        rows.append([p(i),lines(details),p(_qty(item.quantity),right),p(getattr(item,'unit','')),p(money(item.unit_price),right),p(money(getattr(item,'taxable_amount',item.quantity * item.unit_price)),right)])
    widths=[width*f for f in (.07,.43,.085,.085,.15,.18)]
    table=Table(rows,colWidths=widths,repeatRows=1)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), HEADER_BG), ('LINEBELOW', (0, 0), (-1, 0), .7, RULE),
        ('LINEBELOW', (0, 1), (-1, -1), .45, ROW_RULE), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 6), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(table)
    totals=[('Total Basic Value',document.subtotal)]
    if document.discount_total: totals.append(('Discount',-document.discount_total))
    if not no_gst: totals.append(('Taxable Value',getattr(document,'taxable_total',document.subtotal)))
    rates = {Decimal(item.gst_rate) for item in items}
    rate = next(iter(rates)) if len(rates) == 1 else None
    if getattr(prefs, 'show_gst_breakdown', True):
        for label,field in [('CGST','cgst_total'),('SGST','sgst_total'),('IGST','igst_total')]:
            if getattr(document,field,0):
                suffix = ' (' + _pct(rate if label == 'IGST' else rate/2) + ')' if rate is not None else ''
                totals.append((label+suffix,getattr(document,field)))
    elif getattr(document,'tax_total',0):
        totals.append(('GST',document.tax_total))
    totals.append(('GRAND TOTAL',document.grand_total))
    tt = Table([[p(label, strong if i == len(totals)-1 else normal),
                 p(rupee+' '+money(value), numeric if i == len(totals)-1 else right)]
                for i, (label, value) in enumerate(totals)],
               colWidths=[width*.25, widths[-1]], hAlign='RIGHT')
    tt.setStyle(TableStyle([
        ('BACKGROUND', (0, -1), (-1, -1), HEADER_BG), ('LINEABOVE', (0, -1), (-1, -1), .65, RULE),
        ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
    ]))
    story += [Spacer(1, 2*mm), KeepTogether([
        tt, p('Amount in words: '+amount_in_words(document.grand_total).replace('INR ', 'Rupees ', 1), amount),
    ])]
    terms = [term for term in (document.terms or '').splitlines() if term.strip()]
    if getattr(document, 'valid_until', None):
        terms.append(f'Quotation valid until: {document.valid_until:%d %B %Y}')
    if terms:
        story += [p('Commercial terms', heading), *(p(term) for term in terms)]
    if document.notes:
        story += [p('Notes', heading), p(document.notes)]
    def preference_line(label, name):
        if has_branch and name.startswith('bank_'):
            return ''
        if has_branch and name == 'quotation_place':
            return 'Place: ' + document.branch_snapshot['branch_name']
        value = getattr(prefs, name, '')
        return f'{label}: {value}' if value else ''

    company_details = [
        p('Company details', strong), p(legal, strong),
        *([p(billing['branch_name'] + ' (' + billing['branch_code'] + ')', strong)] if has_branch else []),
        lines([billing["address"], preference_line('Bank', 'bank_name'),
               preference_line('Account name', 'bank_account_name'), preference_line('A/c', 'bank_account_number'),
               preference_line('IFSC', 'bank_ifsc'),
               'PAN: ' + pan_from_gstin(billing["gstin"]) if pan_from_gstin(billing["gstin"]) else '',
               'GSTIN: ' + billing["gstin"] if billing["gstin"] else '',
               'Email: ' + billing["email"] if billing["email"] else '', preference_line('CIN', 'quotation_cin')]),
    ]
    sign = [p('For ' + legal, strong)]
    if status in ('ISSUED', 'ACCEPTED'):
        signature = image(getattr(prefs, 'quotation_signature', None), 34*mm, 17*mm)
        seal = image(getattr(prefs, 'quotation_seal', None), 19*mm, 19*mm)
        if signature or seal:
            if signature and seal:
                sign.append(Table([[signature, seal]], colWidths=[37*mm, 22*mm], hAlign='LEFT'))
            else:
                sign.append(signature or seal)
    sign.append(lines([getattr(prefs, 'quotation_signatory', ''), 'Authorized Signatory',
                       getattr(prefs, 'quotation_designation', ''), f'Date: {document.document_date:%d/%m/%Y}',
                       preference_line('Place', 'quotation_place')]))
    closing = Table([[company_details, sign]], colWidths=[width*.55, width*.45])
    closing.setStyle(TableStyle([
        ('LINEABOVE', (0, 0), (-1, 0), .6, RULE), ('VALIGN', (0, 0), (-1, 0), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, 0), 0), ('RIGHTPADDING', (0, 0), (0, 0), 10),
        ('RIGHTPADDING', (1, 0), (1, 0), 0), ('TOPPADDING', (0, 0), (-1, 0), 8),
    ]))
    story += [Spacer(1, 4*mm), closing]
    doc.build(story,onFirstPage=on_page,onLaterPages=on_page)
    return buffer.getvalue()
