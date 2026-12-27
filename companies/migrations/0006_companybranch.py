from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("companies", "0005_durable_company_branding"),
        ("inventory", "0006_expand_product_types"),
    ]
    operations = [
        migrations.CreateModel(
            name="CompanyBranch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("code", models.CharField(max_length=16)),
                ("name", models.CharField(max_length=120)),
                ("address", models.TextField()),
                ("phone", models.CharField(blank=True, max_length=80)),
                ("email", models.EmailField(blank=True, max_length=254)),
                ("state_code", models.CharField(choices=[('01', 'Jammu and Kashmir'), ('02', 'Himachal Pradesh'), ('03', 'Punjab'), ('04', 'Chandigarh'), ('05', 'Uttarakhand'), ('06', 'Haryana'), ('07', 'Delhi'), ('08', 'Rajasthan'), ('09', 'Uttar Pradesh'), ('10', 'Bihar'), ('11', 'Sikkim'), ('12', 'Arunachal Pradesh'), ('13', 'Nagaland'), ('14', 'Manipur'), ('15', 'Mizoram'), ('16', 'Tripura'), ('17', 'Meghalaya'), ('18', 'Assam'), ('19', 'West Bengal'), ('20', 'Jharkhand'), ('21', 'Odisha'), ('22', 'Chhattisgarh'), ('23', 'Madhya Pradesh'), ('24', 'Gujarat'), ('26', 'Dadra and Nagar Haveli and Daman and Diu'), ('27', 'Maharashtra'), ('28', 'Andhra Pradesh (old code)'), ('29', 'Karnataka'), ('30', 'Goa'), ('31', 'Lakshadweep'), ('32', 'Kerala'), ('33', 'Tamil Nadu'), ('34', 'Puducherry'), ('35', 'Andaman and Nicobar Islands'), ('36', 'Telangana'), ('37', 'Andhra Pradesh'), ('38', 'Ladakh'), ('97', 'Other Territory')], max_length=2)),
                ("gstin", models.CharField(blank=True, max_length=15)),
                ("billing_status", models.CharField(choices=[("PENDING", "GST registration pending confirmation"), ("REGISTERED", "GST registered"), ("UNREGISTERED", "Not GST registered")], default="PENDING", max_length=12)),
                ("is_active", models.BooleanField(default=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="%(app_label)s_%(class)s_records", to="companies.company")),
                ("warehouse", models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="billing_branch", to="inventory.warehouse")),
            ],
            options={"ordering": ["name", "pk"], "constraints": [models.UniqueConstraint(fields=("company", "code"), name="unique_company_branch_code"), models.UniqueConstraint(fields=("company", "id"), name="unique_company_branch_id")]},
        ),
        migrations.RunSQL(
            "ALTER TABLE companies_companybranch ADD CONSTRAINT branch_warehouse_company_fk FOREIGN KEY (company_id, warehouse_id) REFERENCES inventory_warehouse (company_id, id) DEFERRABLE INITIALLY DEFERRED",
            reverse_sql="ALTER TABLE companies_companybranch DROP CONSTRAINT branch_warehouse_company_fk",
        ),
    ]
