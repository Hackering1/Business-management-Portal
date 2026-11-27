"""Small helpers shared by the regression tests (not a test module)."""
from django.test import Client as HttpClient
from accounts.models import User
from companies.models import Company, Membership

PASSWORD = "Strong-pass-123!xyz"


def make_company(name="Test Co", state="29", status=Company.Status.ACTIVE):
    return Company.objects.create(name=name, status=status, state_code=state)


def make_user(username, email=None, **extra):
    return User.objects.create_user(username=username, email=email or f"{username}@example.com", password=PASSWORD, **extra)


def join(user, company, role):
    return Membership.objects.create(user=user, company=company, role=role)


def login(user, membership):
    client = HttpClient()
    client.force_login(user)
    session = client.session
    session["active_membership_id"] = membership.pk
    session.save()
    return client
