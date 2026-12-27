from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("invoices", "0002_inventory_product"),
        ("companies", "0006_companybranch"),
    ]
    operations = [
        migrations.AddField(
            model_name="invoice", name="branch",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="%(app_label)s_%(class)s_documents", to="companies.companybranch"),
        ),
        migrations.AddField(
            model_name="invoice", name="branch_snapshot",
            field=models.JSONField(blank=True, default=dict, editable=False),
        ),
        migrations.RunSQL(
            "ALTER TABLE invoices_invoice ADD CONSTRAINT invoices_invoice_branch_company_fk FOREIGN KEY (company_id, branch_id) REFERENCES companies_companybranch (company_id, id) DEFERRABLE INITIALLY DEFERRED",
            reverse_sql="ALTER TABLE invoices_invoice DROP CONSTRAINT invoices_invoice_branch_company_fk",
        ),
    ]
