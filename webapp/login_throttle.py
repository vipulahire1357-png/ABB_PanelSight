"""Shared, database-backed login throttling."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import LoginAttempt

WINDOW = timedelta(minutes=10)
COOLDOWN = timedelta(minutes=5)


def bucket(kind, value):
    return salted_hmac("panelsight.login." + kind, value).hexdigest()


def buckets(username, address):
    return ((bucket("user", username.strip().casefold()[:254]), 10),
            (bucket("source", (address or "unknown")[:128]), 30))


def retry_after(username, address):
    now = timezone.now()
    until = LoginAttempt.objects.filter(key__in=[key for key, _ in buckets(username, address)],
                                        blocked_until__gt=now).values_list("blocked_until", flat=True)
    return max((int((value - now).total_seconds()) + 1 for value in until), default=0)


def record_failure(username, address):
    now = timezone.now()
    with transaction.atomic():
        for key, limit in buckets(username, address):
            # An UPDATE first obtains the SQLite write lock before reading the counter.
            LoginAttempt.objects.filter(key=key).update(key=key)
            row, _ = LoginAttempt.objects.get_or_create(key=key, defaults={"window_started": now})
            if row.blocked_until and row.blocked_until > now:
                continue
            if row.blocked_until or now - row.window_started >= WINDOW:
                row.failures = 0
                row.window_started = now
                row.blocked_until = None
            row.failures += 1
            if row.failures >= limit:
                row.blocked_until = now + COOLDOWN
            row.save()
        LoginAttempt.objects.filter(window_started__lt=now - timedelta(days=30)).delete()
    return retry_after(username, address)


def clear_user(username):
    LoginAttempt.objects.filter(key=buckets(username, "")[0][0]).delete()
