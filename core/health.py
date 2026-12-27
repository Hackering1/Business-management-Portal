from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.db.migrations.recorder import MigrationRecorder
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from redis.exceptions import RedisError


@require_safe
@never_cache
def readiness(request):
    try:
        # Fail readiness before any app server starts accepting branch documents on an old schema.
        required = (
            ("inventory", "0006_expand_product_types"),
            ("companies", "0006_companybranch"),
            ("invoices", "0003_document_branch"),
            ("quotations", "0004_document_branch"),
            ("purchase_orders", "0003_document_branch"),
            ("documents", "0003_durable_document_pdf"),
        )
        migrated = all(MigrationRecorder.Migration.objects.filter(app=app, name=name).exists()
                       for app, name in required)
        if migrated and settings.REDIS_URL:
            cache.get('bizsuite:readiness')
    except (DatabaseError, RedisError, OSError):
        migrated = False
    return JsonResponse({'status': 'ready'} if migrated else {'status': 'unavailable'}, status=200 if migrated else 503)

