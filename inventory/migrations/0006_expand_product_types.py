from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('inventory', '0005_financial_constraints')]
    operations = [
        migrations.RemoveConstraint(model_name='product', name='inv_product_type_valid'),
        migrations.AlterField(model_name='product', name='product_type', field=models.CharField(max_length=20, choices=[('RAW', 'Raw material'), ('SEMI_FINISHED', 'Semi-finished product'), ('FINISHED', 'Finished goods'), ('TRADING', 'Trading goods'), ('SPARE', 'Spare part'), ('CONSUMABLE', 'Consumable'), ('TOOL', 'Tool or equipment')])),
        migrations.AddConstraint(model_name='product', constraint=models.CheckConstraint(condition=models.Q(product_type__in=['RAW', 'SEMI_FINISHED', 'FINISHED', 'TRADING', 'SPARE', 'CONSUMABLE', 'TOOL']), name='inv_product_type_valid')),
    ]
