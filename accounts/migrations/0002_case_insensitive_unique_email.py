import django.db.models.functions.text
from django.db import migrations, models


def normalise_emails(apps, schema_editor):
    """Lower-case every email and stop with a clear message if two accounts would collide.

    Resolve any reported duplicates (merge or change one address) and re-run the migration.
    """
    User = apps.get_model("accounts", "User")
    seen = {}
    for user in User.objects.all().order_by("pk"):
        normalised = (user.email or "").strip().lower()
        seen.setdefault(normalised, []).append(user.pk)
    clashes = {email: ids for email, ids in seen.items() if email and len(ids) > 1}
    if clashes:
        detail = "; ".join(f"{email!r}: user ids {ids}" for email, ids in sorted(clashes.items()))
        raise RuntimeError(
            "Cannot enforce case-insensitive unique emails. These accounts differ only by letter case: "
            f"{detail}. Merge or change one address per group, then re-run migrate."
        )
    for user in User.objects.all():
        normalised = (user.email or "").strip().lower()
        if user.email != normalised:
            User.objects.filter(pk=user.pk).update(email=normalised)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(normalise_emails, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="user",
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower("email"), name="unique_user_email_ci"),
        ),
    ]
