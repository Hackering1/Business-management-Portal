from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import OperationalError
from django.db.migrations.recorder import MigrationRecorder
from django.test import TestCase, SimpleTestCase, override_settings
from django.urls import reverse
from redis.exceptions import ConnectionError as RedisConnectionError


class ReadinessTests(TestCase):
    def test_healthy_database_with_inventory_migration(self):
        response = self.client.get(reverse('readiness'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ready'})
        self.assertIn('no-store', response['Cache-Control'])

    def test_unapplied_inventory_migration_is_not_ready(self):
        MigrationRecorder.Migration.objects.filter(app='inventory', name='0006_expand_product_types').delete()
        response = self.client.get(reverse('readiness'))
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {'status': 'unavailable'})

    @override_settings(REDIS_URL='redis://localhost:6379/1')
    def test_database_and_redis_failures_do_not_expose_details(self):
        for target, error in (('core.health.MigrationRecorder.Migration.objects.filter', OperationalError),
                              ('core.health.cache.get', RedisConnectionError)):
            with self.subTest(target=target), patch(target, side_effect=error('private details')):
                response = self.client.get(reverse('readiness'))
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json(), {'status': 'unavailable'})


class GraphDiagnosticTests(SimpleTestCase):
    @override_settings(EMAIL_BACKEND='config.email_backend.GraphEmailBackend')
    @patch('core.management.commands.check_graph_email.send_mail', return_value=1)
    def test_explicit_mailbox_receives_one_diagnostic(self, send):
        output = StringIO()
        call_command('check_graph_email', recipient='qa@example.test', stdout=output)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[3], ['qa@example.test'])
        self.assertIn('accepted', output.getvalue())
