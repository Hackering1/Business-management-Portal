from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies = [('companies', '0001_initial')]
    operations = [
        migrations.AddField(model_name='companydocumentsettings', name='quotation_website', field=models.URLField(blank=True)),
        migrations.AddField(model_name='companydocumentsettings', name='quotation_cin', field=models.CharField(blank=True,max_length=32)),
        migrations.AddField(model_name='companydocumentsettings', name='quotation_signatory', field=models.CharField(blank=True,max_length=160)),
        migrations.AddField(model_name='companydocumentsettings', name='quotation_designation', field=models.CharField(blank=True,max_length=120)),
        migrations.AddField(model_name='companydocumentsettings', name='quotation_place', field=models.CharField(blank=True,max_length=120)),
        migrations.AddField(model_name='companydocumentsettings', name='quotation_signature', field=models.ImageField(blank=True,upload_to='quotation_signatures/')),
        migrations.AddField(model_name='companydocumentsettings', name='quotation_seal', field=models.ImageField(blank=True,upload_to='quotation_seals/')),
    ]
