"""Company-scoped PDF image preparation; never modifies uploaded originals."""
from io import BytesIO
from PIL import Image, ImageChops
from reportlab.lib import colors
from reportlab.lib.units import mm

from core.branding import PORTAL_CREDIT


def prepared_image(field):
    if not field:
        return None
    try:
        with field.open('rb') as stream, Image.open(stream) as source:
            if max(source.size) > 6000:
                return None
            im = source.convert('RGBA')
        background = Image.new('RGBA', im.size, 'white')
        background.alpha_composite(im)
        rgb = background.convert('RGB')
        diff = ImageChops.difference(rgb, Image.new('RGB', rgb.size, 'white')).convert('L')
        bounds = diff.point(lambda x: 255 if x > 24 else 0).getbbox()
        if not bounds:
            return None
        im = im.crop(bounds)
        im.thumbnail((1200, 1200))
        return im
    except (OSError, ValueError, TypeError, Image.DecompressionBombError):
        return None


def image_buffer(im):
    buf = BytesIO()
    im.save(buf, format='PNG')
    buf.seek(0)
    return buf


def draw_portal_stamp(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(colors.HexColor("#526171"))
    canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 5 * mm, PORTAL_CREDIT)
    canvas.restoreState()
