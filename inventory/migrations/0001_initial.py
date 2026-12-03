# Phase 1 additive catalogue schema; review with makemigrations --check --dry-run.
from decimal import Decimal
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import migrations, models
from django.db.models import F, Q
from django.db.models.functions import Upper, Trim
import inventory.validators


class Migration(migrations.Migration):
    initial = True
    dependencies = [("companies", "0003_quotation_watermark")]
    operations = [
        migrations.CreateModel(name='InventorySettings', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('company', models.OneToOneField(on_delete=models.PROTECT, related_name='inventory_settings', to='companies.company')),
            ('is_enabled', models.BooleanField(default=False)),
        ], options={
        }),
        migrations.CreateModel(name='ProductCategory', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('company', models.ForeignKey(on_delete=models.PROTECT, related_name='%(app_label)s_%(class)s_records', to='companies.company')),
            ('parent', models.ForeignKey(on_delete=models.PROTECT, null=True, blank=True, related_name='children', to='inventory.productcategory')),
            ('name', models.CharField(max_length=120)),
            ('code', models.CharField(max_length=32, validators=[inventory.validators.validate_code])),
            ('description', models.TextField(blank=True)),
            ('is_active', models.BooleanField(default=True)),
        ], options={
            'ordering': ['name', 'pk'],
            'constraints': [models.UniqueConstraint(fields=['company', 'code'], name='inv_cat_code_uq'), models.UniqueConstraint(fields=['company', 'id'], name='inv_cat_tenant_id_uq'), models.CheckConstraint(condition=Q(code=Upper(Trim('code'))) & ~Q(code=''), name='inv_cat_code_norm'), models.CheckConstraint(condition=~Q(parent=F('id')), name='inv_cat_not_self')],
        }),
        migrations.CreateModel(name='UnitOfMeasure', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('company', models.ForeignKey(on_delete=models.PROTECT, related_name='%(app_label)s_%(class)s_records', to='companies.company')),
            ('name', models.CharField(max_length=80)),
            ('code', models.CharField(max_length=24, validators=[inventory.validators.validate_code])),
            ('allow_fractional', models.BooleanField(default=False)),
            ('is_active', models.BooleanField(default=True)),
        ], options={
            'ordering': ['name', 'pk'],
            'constraints': [models.UniqueConstraint(fields=['company', 'code'], name='inv_unit_code_uq'), models.UniqueConstraint(fields=['company', 'id'], name='inv_unit_tenant_id_uq'), models.CheckConstraint(condition=Q(code=Upper(Trim('code'))) & ~Q(code=''), name='inv_unit_code_norm')],
        }),
        migrations.CreateModel(name='Product', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('company', models.ForeignKey(on_delete=models.PROTECT, related_name='%(app_label)s_%(class)s_records', to='companies.company')),
            ('category', models.ForeignKey(on_delete=models.PROTECT, related_name='products', to='inventory.productcategory')),
            ('base_unit', models.ForeignKey(on_delete=models.PROTECT, related_name='products', to='inventory.unitofmeasure')),
            ('name', models.CharField(max_length=200)),
            ('sku', models.CharField(max_length=64, validators=[inventory.validators.validate_code])),
            ('product_code', models.CharField(max_length=64, blank=True, validators=[inventory.validators.validate_code])),
            ('description', models.TextField(blank=True)),
            ('product_type', models.CharField(max_length=20, choices=[('RAW', 'Raw material'), ('SEMI_FINISHED', 'Semi-finished product'), ('FINISHED', 'Finished goods'), ('TRADING', 'Trading goods')])),
            ('hsn_code', models.CharField(max_length=12, blank=True, validators=[inventory.validators.validate_hsn])),
            ('gst_rate', models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'), validators=[MinValueValidator(0), MaxValueValidator(100)], help_text='User-supplied GST default; zero does not certify exemption.')),
            ('purchase_price', models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)], help_text='Optional purchase price default (INR).')),
            ('selling_price', models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)], help_text='Optional selling price default (INR).')),
            ('track_batches', models.BooleanField(default=False)),
            ('track_expiry', models.BooleanField(default=False)),
            ('is_active', models.BooleanField(default=True)),
        ], options={
            'ordering': ['name', 'pk'],
            'constraints': [models.UniqueConstraint(fields=['company', 'sku'], name='inv_product_sku_uq'), models.UniqueConstraint(fields=['company', 'product_code'], condition=~Q(product_code=''), name='inv_product_code_uq'), models.UniqueConstraint(fields=['company', 'id'], name='inv_product_tenant_id_uq'), models.CheckConstraint(condition=Q(sku=Upper(Trim('sku'))) & ~Q(sku=''), name='inv_product_sku_norm'), models.CheckConstraint(condition=Q(product_code=Upper(Trim('product_code'))), name='inv_product_code_norm'), models.CheckConstraint(condition=Q(purchase_price__isnull=True) | Q(purchase_price__gte=0), name='inv_purchase_price_nonneg'), models.CheckConstraint(condition=Q(selling_price__isnull=True) | Q(selling_price__gte=0), name='inv_selling_price_nonneg'), models.CheckConstraint(condition=Q(gst_rate__gte=0, gst_rate__lte=100), name='inv_gst_range'), models.CheckConstraint(condition=Q(product_type__in=['RAW', 'SEMI_FINISHED', 'FINISHED', 'TRADING']), name='inv_product_type_valid'), models.CheckConstraint(condition=Q(track_expiry=False) | Q(track_batches=True), name='inv_expiry_requires_batch')],
            'indexes': [models.Index(fields=['company', 'is_active', 'name'], name='inv_product_list_idx')],
        }),
        migrations.CreateModel(name='ProductImage', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('created_at', models.DateTimeField(auto_now_add=True)),
            ('updated_at', models.DateTimeField(auto_now=True)),
            ('company', models.ForeignKey(on_delete=models.PROTECT, related_name='%(app_label)s_%(class)s_records', to='companies.company')),
            ('product', models.ForeignKey(on_delete=models.PROTECT, related_name='images', to='inventory.product')),
            ('image', models.ImageField(upload_to=inventory.validators.product_image_path, max_length=200)),
            ('alt_text', models.CharField(max_length=160, blank=True)),
            ('is_primary', models.BooleanField(default=False)),
            ('sort_order', models.PositiveIntegerField(default=0)),
        ], options={
            'ordering': ['-is_primary', 'sort_order', 'pk'],
            'constraints': [models.UniqueConstraint(fields=['product'], condition=Q(is_primary=True), name='inv_one_primary_image')],
        }),
    ]
