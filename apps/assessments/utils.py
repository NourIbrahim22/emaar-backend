from .models import AuditLog


def log_action(user, action_type, entity_id=None):
    """
    تسجيل عملية حساسة في AuditLog.
    entity_id اختياري لتتبع العنصر المتأثر.
    """
    return AuditLog.objects.create(
        user=user,
        action_type=action_type,
    )