from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower

class PortalUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_platform_admin", True)
        return super().create_superuser(username, email, password, **extra_fields)

class User(AbstractUser):
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=160, blank=True)
    is_platform_admin = models.BooleanField(default=False)

    objects = PortalUserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            # Email identity is case-insensitive: "A@x.com" and "a@x.com" are one account.
            models.UniqueConstraint(Lower("email"), name="unique_user_email_ci"),
        ]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def validate_unique(self, exclude=None):
        super().validate_unique(exclude=exclude)
        if self.email and (exclude is None or "email" not in exclude):
            clash = type(self).objects.filter(email__iexact=self.email.strip())
            if self.pk:
                clash = clash.exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError({"email": "A user with this email address already exists."})

    def __str__(self):
        return self.full_name or self.username
