from django import forms
from django.db.models import Q
from .models import InventorySettings, ProductCategory, UnitOfMeasure, Product, ProductImage
from .validators import normalize_image


class StyledForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-check-input' if isinstance(field.widget, forms.CheckboxInput) else 'form-select' if isinstance(field.widget, forms.Select) else 'form-control')


class SettingsForm(StyledForm):
    class Meta:
        model = InventorySettings
        fields = ['is_enabled', 'manufacturing_enabled']

    def clean(self):
        data = super().clean()
        if data.get('manufacturing_enabled') and not data.get('is_enabled'):
            self.add_error('manufacturing_enabled', 'Enable Inventory first.')
        return data


class CompanyForm(StyledForm):
    def __init__(self, *args, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        self.instance.company = company

    def clean(self):
        data = super().clean()
        for name in ('code', 'sku', 'product_code'):
            if name in data:
                data[name] = data[name].strip().upper()
                if data[name] and type(self.instance).objects.filter(company=self.company, **{name: data[name]}).exclude(pk=self.instance.pk).exists():
                    self.add_error(name, 'This identifier is already in use in this company.')
        return data


class CodeField(forms.CharField):
    def to_python(self, value):
        return super().to_python(value).upper()


class CategoryForm(CompanyForm):
    code = CodeField(max_length=32)

    class Meta:
        model = ProductCategory
        fields = ['name', 'code', 'parent', 'description']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['parent'].queryset = ProductCategory.objects.filter(company=self.company).filter(Q(is_active=True) | Q(pk=self.instance.parent_id)).exclude(pk=self.instance.pk)


class UnitForm(CompanyForm):
    code = CodeField(max_length=24)

    class Meta:
        model = UnitOfMeasure
        fields = ['name', 'code', 'allow_fractional']


class ProductForm(CompanyForm):
    sku = CodeField(max_length=64)
    product_code = CodeField(max_length=64, required=False)
    basic_fields = ('name', 'sku', 'product_type', 'category', 'base_unit')

    class Meta:
        model = Product
        fields = ['name', 'sku', 'product_code', 'product_type', 'category', 'base_unit', 'description', 'hsn_code', 'gst_rate', 'purchase_price', 'selling_price', 'minimum_stock', 'track_batches', 'track_expiry']
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['minimum_stock'].required = False
        self.fields['sku'].label = 'SKU'
        self.fields['sku'].help_text = 'A unique stock code, for example BRG-001.'
        self.fields['category'].help_text = 'A group for similar products, such as Spare parts.'
        self.fields['base_unit'].help_text = 'How you count stock, such as Pieces or Kilograms.'
        for field, model in [('category', ProductCategory), ('base_unit', UnitOfMeasure)]:
            self.fields[field].queryset = model.objects.filter(company=self.company).filter(Q(is_active=True) | Q(pk=getattr(self.instance, f'{field}_id')))

    def clean(self):
        data = super().clean()
        peers = Product.objects.filter(company=self.company).exclude(pk=self.instance.pk)
        for field, other_field in (('sku', 'product_code'), ('product_code', 'sku')):
            value = data.get(field)
            # Keep existing collisions editable so legacy products can be corrected.
            if value and value != getattr(self.instance, field) and peers.filter(**{f'{other_field}__iexact': value}).exists():
                self.add_error(field, 'Another product already uses this value as its SKU or product code. Choose a unique value.')
        return data

    @property
    def optional_fields(self):
        return [field for field in self.visible_fields() if field.name not in self.basic_fields]

    @property
    def optional_fields_have_errors(self):
        return any(field.errors for field in self.optional_fields)

    def clean_minimum_stock(self):
        value = self.cleaned_data.get('minimum_stock')
        return self.instance.minimum_stock if value is None and self.instance.pk else (value if value is not None else 0)


class ProductImageForm(StyledForm):
    class Meta:
        model = ProductImage
        fields = ['image', 'alt_text', 'is_primary', 'sort_order']
        widgets = {'image': forms.FileInput(attrs={'accept': 'image/jpeg,image/png,image/webp'})}

    def clean_image(self):
        return normalize_image(self.cleaned_data['image'])
