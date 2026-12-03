"""PostgreSQL composite foreign keys: an object cannot reference another tenant."""
from django.db import migrations


RELATIONSHIPS = (
    ('inventory_productcategory', 'inv_cat_parent_tenant_fk', 'parent_id', 'inventory_productcategory'),
    ('inventory_product', 'inv_product_cat_tenant_fk', 'category_id', 'inventory_productcategory'),
    ('inventory_product', 'inv_product_unit_tenant_fk', 'base_unit_id', 'inventory_unitofmeasure'),
    ('inventory_productimage', 'inv_image_product_tenant_fk', 'product_id', 'inventory_product'),
)


class Migration(migrations.Migration):
    dependencies = [('inventory', '0001_initial')]
    operations = [
        migrations.RunSQL(
            sql=f'ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY (company_id, {column}) REFERENCES {target} (company_id, id) DEFERRABLE INITIALLY DEFERRED;',
            reverse_sql=f'ALTER TABLE {table} DROP CONSTRAINT {name};',
        ) for table, name, column, target in RELATIONSHIPS
    ]
