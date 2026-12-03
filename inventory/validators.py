from io import BytesIO
import re
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from .constants import MAX_IMAGE_BYTES, MAX_IMAGE_DIMENSION


def validate_code(value):
    if value and not re.fullmatch(r'[A-Z0-9][A-Z0-9_.-]*', value):
        raise ValidationError('Use letters, numbers, dots, underscores or hyphens; begin with a letter or number.')


def validate_hsn(value):
    if value and not re.fullmatch(r'[0-9]{4,8}', value):
        raise ValidationError('Enter a numeric HSN code of 4, 6 or 8 digits.')
    if value and len(value) not in (4, 6, 8):
        raise ValidationError('Enter a numeric HSN code of 4, 6 or 8 digits.')


def product_image_path(instance, filename):
    return f'inventory_private/{instance.company_id}/{instance.product_id}/{uuid4().hex}.png'


def normalize_image(upload):
    if upload.size > MAX_IMAGE_BYTES:
        raise ValidationError('Image must be 5 MB or smaller.')
    try:
        upload.seek(0)
        with Image.open(upload) as image:
            if image.format not in {'JPEG', 'PNG', 'WEBP'} or getattr(image, 'n_frames', 1) != 1:
                raise ValidationError('Upload a still JPEG, PNG or WebP image.')
            if max(image.size) > MAX_IMAGE_DIMENSION:
                raise ValidationError('Image dimensions must not exceed 3000 pixels.')
            image.load()
            normalized = ImageOps.exif_transpose(image).convert('RGBA')
            # Rebuild pixel data to discard source metadata.
            clean = Image.new('RGBA', normalized.size)
            clean.paste(normalized)
            buffer = BytesIO()
            clean.save(buffer, format='PNG')
            if buffer.tell() > MAX_IMAGE_BYTES:
                raise ValidationError('Normalized image exceeds 5 MB.')
            return ContentFile(buffer.getvalue(), name='product.png')
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError('Upload a valid image file.') from exc
