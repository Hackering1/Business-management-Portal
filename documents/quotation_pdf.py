"""Commercial quotation only. Financial amounts are persisted document values."""
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from .branding import prepared_image, image_buffer
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, Image, KeepTogether
from .pdf_template import _fonts, _qty, _pct, amount_in_words, pan_from_gstin


def build_quotation_pdf(document):
    company = document.company
    prefs = getattr(company, 'document_settings', None)
    regular, bold, rupee = _fonts()
    normal = ParagraphStyle('quote', fontName=regular, fontSize=9.5, leading=11.5)
    strong = ParagraphStyle('quote-bold', parent=normal, fontName=bold)
    right = ParagraphStyle('quote-right', parent=normal, alignment=TA_RIGHT)
    center = ParagraphStyle('quote-center', parent=strong, alignment=TA_CENTER, fontSize=11, leading=14)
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
    legal = company.legal_name or company.name
    footer_text = ' | '.join(v for v in [company.address, ('CIN: ' + getattr(prefs, 'quotation_cin', '')) if getattr(prefs, 'quotation_cin', '') else ''] if v)
    footer = lines([footer_text, getattr(prefs, 'footer_text', '')], ParagraphStyle('quote-footer', parent=small, alignment=TA_CENTER))
    _, fh = footer.wrap(width, 1000)
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=margin, rightMargin=margin, topMargin=8*mm, bottomMargin=max(18*mm, fh+25))
    watermark = prepared_image(getattr(prefs, 'quotation_watermark', None))
    if watermark is not None:
        watermark.putalpha(watermark.getchannel('A').point(lambda a: int(a * .12)))
        watermark = ImageReader(image_buffer(watermark))
    def on_page(canvas, doc):
        if watermark is not None:
            canvas.drawImage(watermark, A4[0]/2-42*mm, A4[1]/2-42*mm, 84*mm, 84*mm, preserveAspectRatio=True, anchor='c', mask='auto')
        for i in range(100):
            canvas.setFillColor(colors.Color(.05 + .65*i/100, .55 + .35*i/100, .78 + .18*i/100))
            canvas.rect(margin+(A4[0]-2*margin)*i/100, fh+18, (A4[0]-2*margin)/100+.2, 3, stroke=0, fill=1)
        footer.drawOn(canvas, margin+6, 12)
    logo = image(company.logo, 48*mm, 28*mm) if getattr(prefs, 'show_logo', True) else ''
    header = Table([[logo or p(legal, strong), lines([company.phone, company.email, getattr(prefs, 'quotation_website', '')], right)]], colWidths=[width*.45,width*.55])
    header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
    story = [header, p('COMMERCIAL QUOTATION', center)]
    status = getattr(document,'status','')
    if status in ('DRAFT','CANCELLED','REJECTED','EXPIRED'):
        story.append(p(status, center))
    story.append(lines([f'Date: {document.document_date:%d %B %Y}', f'Quotation No.: {document.document_number}'], right))
    enquiry = getattr(document,'enquiry',None)
    ref = getattr(enquiry,'enquiry_number','') if enquiry and getattr(enquiry,'company_id',None)==getattr(document,'company_id',None) else ''
    if ref: story.append(p('Reference: Enquiry No. '+ref,strong))
    party = document.client
    if getattr(party,'company_id',None)!=getattr(document,'company_id',None):
        raise ValueError('Quotation client belongs to another company')
    story += [Spacer(1,6),p('To:',strong),lines([party.contact_person,party.name,party.address, getattr(party, "email", ""), "GSTIN: "+party.gstin if getattr(party,"gstin", "") else ""]),Spacer(1,7)]
    subject = getattr(document,'subject','')
    if subject: story.append(p('Subject: '+(subject if subject.lower().startswith('quotation') else 'Quotation for '+subject),strong))
    if ref: story.append(p('Reference: Enquiry No. '+ref,strong))
    story += [Spacer(1,6),p('Dear Sir/Madam,'),p(('With reference to your enquiry, we' if ref else 'We')+' are pleased to submit our commercial quotation for the following materials/services.'),p('1. Price Schedule',strong)]
    rows = [[p(x,strong) for x in ['Sl. No.','Description','Qty','Unit',f'Rate ({rupee})',f'Amount ({rupee})\nexcl. GST']]]
    items = list(document.items.all())
    for i,item in enumerate(items,1):
        details=[item.description]
        if getattr(prefs,'show_hsn_sac',True) and item.hsn_sac: details.append('HSN/SAC: '+item.hsn_sac)
        if getattr(item,'discount_percent',0): details.append('Discount: '+_pct(item.discount_percent))
        if getattr(prefs,'show_gst_breakdown',True): details.append('GST: '+_pct(item.gst_rate))
        rows.append([p(i),lines(details),p(_qty(item.quantity),right),p(getattr(item,'unit','')),p(money(item.unit_price),right),p(money(getattr(item,'taxable_amount',item.quantity * item.unit_price)),right)])
    widths=[width*f for f in (.075,.47,.075,.08,.14,.16)]
    table=Table(rows,colWidths=widths,repeatRows=1)
    table.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.45,colors.black),('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.white),('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),2),('BOTTOMPADDING',(0,0),(-1,-1),2)]))
    story.append(table)
    totals=[('Total Basic Value',document.subtotal)]
    if document.discount_total: totals.append(('Discount',-document.discount_total))
    totals.append(('Taxable Value',getattr(document,'taxable_total',document.subtotal)))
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
    tt=Table([[p(label,strong),p(money(value),right)] for label,value in totals],colWidths=[width-widths[-1],widths[-1]])
    tt.setStyle(TableStyle([('GRID',(0,0),(-1,-1),.45,colors.black),('BACKGROUND',(0,-1),(-1,-1),colors.HexColor('#e8f0f4')),('VALIGN',(0,0),(-1,-1),'TOP')]))
    story += [KeepTogether([tt,p('Total Quotation Value: '+rupee+' '+money(document.grand_total),strong),p('Amount in Words: '+amount_in_words(document.grand_total).replace('INR ','Rupees ',1))]),Spacer(1,7),p('2. Commercial Terms',strong)]
    for term in (document.terms or '').splitlines():
        if term.strip(): story.append(p(term))
    if getattr(document,'valid_until',None): story.append(p(f'Quotation valid until: {document.valid_until:%d %B %Y}'))
    if document.notes: story.append(p(document.notes))
    story += [Spacer(1,8),p('Company Details:',strong),p(legal,strong),lines([company.address, 'Bank: '+prefs.bank_name if getattr(prefs,'bank_name','') else '', 'Account name: '+prefs.bank_account_name if getattr(prefs,'bank_account_name','') else '', 'A/c: '+prefs.bank_account_number if getattr(prefs,'bank_account_number','') else '', 'IFSC: '+prefs.bank_ifsc if getattr(prefs,'bank_ifsc','') else '', 'PAN: '+pan_from_gstin(company.gstin) if pan_from_gstin(company.gstin) else '', 'GSTIN: '+company.gstin if company.gstin else '', 'Email: '+company.email if company.email else '', 'CIN: '+prefs.quotation_cin if getattr(prefs,'quotation_cin','') else '']),Spacer(1,8),p('Thank you for considering '+legal+' as your supplier.')]
    sign=[p('For '+legal,strong)]
    if status in ('ISSUED','ACCEPTED'):
        signature=image(getattr(prefs,'quotation_signature',None),35*mm,22*mm)
        seal=image(getattr(prefs,'quotation_seal',None),28*mm,28*mm)
        if signature or seal: sign.append(Table([[signature,seal]],colWidths=[42*mm,30*mm],hAlign='LEFT'))
    sign += [lines([getattr(prefs,'quotation_signatory',''), 'Authorized Signatory',getattr(prefs,'quotation_designation',''),f'Date: {document.document_date:%d/%m/%Y}', 'Place: '+prefs.quotation_place if getattr(prefs,'quotation_place','') else ''])]
    story += [Spacer(1,8),KeepTogether(sign)]
    doc.build(story,onFirstPage=on_page,onLaterPages=on_page)
    return buffer.getvalue()
