from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('companies', '0002_quotation_branding')]
    operations = [migrations.AddField(model_name='companydocumentsettings', name='quotation_watermark', field=models.ImageField(blank=True, upload_to='quotation_watermarks/'))]
