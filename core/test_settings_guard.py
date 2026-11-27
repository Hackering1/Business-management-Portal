"""F-21: unsafe production configuration must fail fast."""
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from config.security import validate_production_settings

GOOD_KEY = "k" * 64


class ProductionGuardTests(SimpleTestCase):
    def test_debug_mode_is_not_restricted(self):
        validate_production_settings(debug=True, secret_key="short", redis_url="")

    def test_valid_production_configuration_passes(self):
        validate_production_settings(debug=False, secret_key=GOOD_KEY, redis_url="redis://cache:6379/1")

    def test_short_secret_key_rejected(self):
        with self.assertRaises(ImproperlyConfigured):
            validate_production_settings(debug=False, secret_key="x" * 38, redis_url="redis://cache:6379/1")

    def test_placeholder_secret_key_rejected(self):
        with self.assertRaises(ImproperlyConfigured):
            validate_production_settings(debug=False, secret_key="replace-this-with-a-long-random-secret", redis_url="redis://c/1")

    def test_missing_shared_cache_rejected_unless_explicitly_allowed(self):
        with self.assertRaises(ImproperlyConfigured):
            validate_production_settings(debug=False, secret_key=GOOD_KEY, redis_url="")
        validate_production_settings(debug=False, secret_key=GOOD_KEY, redis_url="", allow_local_cache=True)
