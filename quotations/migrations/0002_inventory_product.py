from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('quotations','0001_initial'),('inventory','0004_operations_constraints')]
    operations = [
        migrations.AddField(model_name='quotationitem', name='product', field=models.ForeignKey('inventory.product',null=True,blank=True,on_delete=models.PROTECT)),
        migrations.AddField(model_name='quotationitem', name='product_sku', field=models.CharField(max_length=64,blank=True,default='')),
    ]
