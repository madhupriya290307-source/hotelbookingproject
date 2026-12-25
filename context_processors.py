from .models import Notification


def notifications_context(request):
    """Provide unread notification count for the logged-in user across all pages."""
    if request.user.is_authenticated:
        unread_count = Notification.objects.filter(
            user=request.user,
            is_read=False
        ).count()
        return {"unread_notifications_count": unread_count}
    return {"unread_notifications_count": 0}
