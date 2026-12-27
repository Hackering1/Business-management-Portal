from django.db import migrations, models
import django.db.models.deletion
import documents.models
import documents.pdf_storage


class Migration(migrations.Migration):
    dependencies = [
        ("documents", "0002_email_submission_tracking"),
        ("companies", "0006_companybranch"),
    ]
    operations = [
        migrations.CreateModel(
            name="DocumentPDFBlob",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=255, unique=True)),
                ("content", models.BinaryField(editable=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("company", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="document_pdf_blobs", to="companies.company")),
            ],
        ),
        migrations.AlterField(
            model_name="documentattachment", name="file",
            field=models.FileField(max_length=255, storage=documents.pdf_storage.DocumentPDFStorage(), upload_to=documents.models.document_attachment_path),
        ),
    ]
