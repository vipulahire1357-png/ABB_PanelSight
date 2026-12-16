"""Local health checks with no gateway calls or sensitive output."""
from pathlib import Path
from django.conf import settings
from django.db import connection, DatabaseError
from django.http import JsonResponse
from django.views.decorators.http import require_GET


@require_GET
def live(request):
    return JsonResponse({"status": "alive"})


@require_GET
def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        if not Path(settings.REFERENCE_ROOT).is_dir():
            raise OSError
    except (DatabaseError, OSError):
        return JsonResponse({"status": "not_ready"}, status=503)
    return JsonResponse({"status": "ready"})
