from datetime import timedelta

from django.utils import timezone


# The runtime can report container completion after the kernel OOM.
# Limit the window to avoid matching unrelated child OOMs from the same execution.
OOM_BEFORE_FINISH = timedelta(seconds=30)
OOM_AFTER_FINISH = timedelta(seconds=10)


def as_aware_datetime(value):
    # The SDK returns aware datetimes, but USE_TZ=False returns naive DB values.
    if timezone.is_naive(value):
        return timezone.make_aware(value, timezone.get_default_timezone())
    return value


def _critical_oom_bounds(finished_at):
    finished_at = as_aware_datetime(finished_at)
    return finished_at - OOM_BEFORE_FINISH, finished_at + OOM_AFTER_FINISH


def is_critical_oom(container, happened_at):
    if container.oom_killed_at is None:
        return False

    earliest, latest = _critical_oom_bounds(container.oom_killed_at)
    return earliest <= as_aware_datetime(happened_at) <= latest


def record_oom_termination(container, terminated):
    """Called while the pod collector holds this container's database row lock."""
    if terminated.reason != 'OOMKilled' or terminated.finished_at is None:
        return

    container.oom_killed_at = terminated.finished_at
    container.save(update_fields=['oom_killed_at'])

    earliest, latest = _critical_oom_bounds(terminated.finished_at)
    events = container.oomevent_set.filter(
        is_critical=False,
        happened_at__range=(earliest, latest),
    )
    for event in events:
        event.is_critical = True
        event.save(update_fields=['is_critical'])
