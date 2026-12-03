from io import BytesIO
from tempfile import TemporaryDirectory
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from core.testing import login
from inventory.models import ProductImage
from .helpers import CatalogueCase


def image_upload():
    buffer = BytesIO()
    Image.new('RGB', (24, 24), 'blue').save(buffer, format='PNG')
    return SimpleUploadedFile('sample.png', buffer.getvalue(), content_type='image/png')


class ImageTests(CatalogueCase):
    def setUp(self):
        super().setUp()
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        config = override_settings(MEDIA_ROOT=media.name)
        config.enable()
        self.addCleanup(config.disable)

    def test_upload_access_primary_and_remove(self):
        url = reverse('inventory_product_image_add', args=[self.product.pk])
        self.assertEqual(self.client.post(url, {'image': image_upload(), 'sort_order': 0}).status_code, 302)
        first = ProductImage.objects.get(product=self.product)
        self.assertTrue(first.is_primary)
        self.assertEqual(self.client.post(url, {'image': image_upload(), 'sort_order': 1, 'is_primary': 'on'}).status_code, 302)
        second = ProductImage.objects.get(product=self.product, is_primary=True)
        self.assertNotEqual(first.pk, second.pk)
        c = login(self.staff, self.staff_membership)
        view = c.get(reverse('inventory_product_image_view', args=[second.pk]))
        self.assertEqual(view.status_code, 200)
        self.assertEqual(view['Cache-Control'], 'private, no-store')
        self.assertTrue(b''.join(view.streaming_content))
        self.assertEqual(c.post(reverse('inventory_product_image_remove', args=[second.pk])).status_code, 403)
        foreign = ProductImage.objects.create(company=self.other, product=self.other_product, image='private.png')
        self.assertEqual(c.get(reverse('inventory_product_image_view', args=[foreign.pk])).status_code, 404)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('inventory_product_image_remove', args=[second.pk]))
        first.refresh_from_db()
        self.assertTrue(first.is_primary)
        self.assertFalse(ProductImage.objects.filter(pk=second.pk).exists())

    def test_reject_invalid_and_limit_uploads(self):
        url = reverse('inventory_product_image_add', args=[self.product.pk])
        response = self.client.post(url, {'image': SimpleUploadedFile('fake.png', b'not an image'), 'sort_order': 0})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        for n in range(5):
            self.assertEqual(self.client.post(url, {'image': image_upload(), 'sort_order': n}).status_code, 302)
        response = self.client.post(url, {'image': image_upload(), 'sort_order': 9})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(ProductImage.objects.filter(product=self.product).count(), 5)
