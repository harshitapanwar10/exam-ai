from .models import AdminActivityLog


def client_ip(request):
    if request is None:
        return None
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or None


def log_admin_action(actor, action, target_type="", target_id="", details=None, request=None):
    """Record an important administrative/moderation action (append-only)."""
    return AdminActivityLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None,
        action=action, target_type=target_type, target_id=str(target_id or ""),
        details=details or {}, ip_address=client_ip(request),
    )
