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
        # The catalogue requires the expanded product-type constraint.
        migrated = MigrationRecorder.Migration.objects.filter(
            app='inventory', name='0006_expand_product_types',
        ).exists()
        if migrated and settings.REDIS_URL:
            cache.get('bizsuite:readiness')
    except (DatabaseError, RedisError, OSError):
        migrated = False
    return JsonResponse({'status': 'ready'} if migrated else {'status': 'unavailable'}, status=200 if migrated else 503)
