from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.conf import settings


class Command(BaseCommand):
    help = 'Send one Microsoft Graph delivery diagnostic to an explicitly supplied test mailbox.'

    def add_arguments(self, parser):
        parser.add_argument('--recipient', required=True)

    def handle(self, *args, recipient, **options):
        if settings.EMAIL_BACKEND != 'config.email_backend.GraphEmailBackend':
            raise CommandError('Set EMAIL_BACKEND to the Microsoft Graph backend before running this diagnostic.')
        try:
            validate_email(recipient)
        except ValidationError as exc:
            raise CommandError('Enter a valid test mailbox address.') from exc
        sent = send_mail('BizSuite email delivery diagnostic', 'This message verifies Graph submission from BizSuite.',
                         None, [recipient], fail_silently=False)
        if sent != 1:
            raise CommandError('Microsoft Graph did not accept the diagnostic message.')
        self.stdout.write(self.style.SUCCESS('Microsoft Graph accepted the diagnostic message.'))
