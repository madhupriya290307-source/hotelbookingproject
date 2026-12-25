from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.auth.models import AnonymousUser
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme

CUSTOMER_SESSION_KEY = "_ds_customer_auth"
ADMIN_SESSION_KEY = "_ds_admin_auth"
CUSTOMER_LAST_URL_KEY = "_ds_customer_last_url"
DEFAULT_BACKEND = "django.contrib.auth.backends.ModelBackend"

EXCLUDED_RETURN_PREFIXES = (
    "/admin/",
    "/admin-dashboard/",
    "/admin-login/",
    "/admin-logout/",
    "/login/",
    "/customer-login/",
    "/logout/",
    "/register/",
    "/go-to-website/",
    "/ai-assistant/",
    "/food-order-status/",
    "/refund-status-live/",
    "/static/",
    "/media/",
    "/favicon.ico",
    "/add-to-cart/",
    "/decrease-cart/",
    "/remove-from-cart/",
    "/notifications/",
)


def _is_staff_user(user):
    return bool(user and user.is_authenticated and (user.is_staff or user.is_superuser))


def _load_user_from_slot(session, slot_key, *, require_staff=False, forbid_staff=False):
    slot = session.get(slot_key)
    if not isinstance(slot, dict):
        return AnonymousUser()

    user_id = slot.get("user_id")
    session_hash = slot.get("hash")
    backend = slot.get("backend") or DEFAULT_BACKEND
    if not user_id:
        return AnonymousUser()

    User = get_user_model()
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return AnonymousUser()

    expected_hash = user.get_session_auth_hash()
    if session_hash and not constant_time_compare(str(session_hash), str(expected_hash)):
        return AnonymousUser()

    if require_staff and not _is_staff_user(user):
        return AnonymousUser()
    if forbid_staff and _is_staff_user(user):
        return AnonymousUser()

    user.backend = backend
    return user


def _clear_legacy_django_auth_for(session, *, staff_only=False, customer_only=False):
    """Remove Django's legacy _auth_user_id ONLY if it matches the role being logged out."""
    legacy_id = session.get(SESSION_KEY)
    if not legacy_id:
        return
    User = get_user_model()
    legacy_user = User.objects.filter(pk=legacy_id).first()
    if legacy_user is None:
        session.pop(SESSION_KEY, None)
        session.pop(BACKEND_SESSION_KEY, None)
        session.pop(HASH_SESSION_KEY, None)
        return
    if staff_only and not _is_staff_user(legacy_user):
        return
    if customer_only and _is_staff_user(legacy_user):
        return
    session.pop(SESSION_KEY, None)
    session.pop(BACKEND_SESSION_KEY, None)
    session.pop(HASH_SESSION_KEY, None)


def login_customer(request, user):
    """Sign in a customer in an isolated session slot without affecting Admin session."""
    if _is_staff_user(user):
        raise ValueError("Staff users cannot be logged into the customer session slot.")
    backend = getattr(user, "backend", None) or DEFAULT_BACKEND
    request.session[CUSTOMER_SESSION_KEY] = {
        "user_id": user.pk,
        "backend": backend,
        "hash": user.get_session_auth_hash(),
    }
    _clear_legacy_django_auth_for(request.session, customer_only=True)
    request.session.cycle_key()
    request.session.modified = True
    request.customer_user = user
    request.user = user


def logout_customer(request):
    """Sign out ONLY the customer session slot; preserve Admin session & unrelated state."""
    request.session.pop(CUSTOMER_SESSION_KEY, None)
    _clear_legacy_django_auth_for(request.session, customer_only=True)
    request.session.modified = True
    request.customer_user = AnonymousUser()
    request.user = AnonymousUser()


def login_admin(request, user):
    """Sign in an admin in an isolated session slot without affecting Customer session."""
    if not _is_staff_user(user):
        raise ValueError("Only staff/superusers can be logged into the admin session slot.")
    backend = getattr(user, "backend", None) or DEFAULT_BACKEND
    request.session[ADMIN_SESSION_KEY] = {
        "user_id": user.pk,
        "backend": backend,
        "hash": user.get_session_auth_hash(),
    }
    _clear_legacy_django_auth_for(request.session, staff_only=True)
    request.session.cycle_key()
    request.session.modified = True
    request.admin_user = user


def logout_admin(request):
    """Sign out ONLY the admin session slot; preserve Customer session & booking state."""
    request.session.pop(ADMIN_SESSION_KEY, None)
    _clear_legacy_django_auth_for(request.session, staff_only=True)
    request.session.modified = True
    request.admin_user = AnonymousUser()


def is_safe_customer_return_url(url, request):
    if not url or not isinstance(url, str):
        return False
    if not url.startswith("/"):
        return False
    if not url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}):
        return False
    path_only = url.split("?", 1)[0].split("#", 1)[0]
    if any(path_only.startswith(prefix) for prefix in EXCLUDED_RETURN_PREFIXES):
        return False
    # Handle exact '/notifications' without trailing slash
    if path_only in ("/admin", "/admin-dashboard", "/admin-login", "/admin-logout",
                     "/login", "/customer-login", "/logout", "/register",
                     "/go-to-website", "/notifications"):
        return False
    return True


def _is_admin_backend_path(path):
    """Paths whose request.user should be the isolated Admin session user."""
    if path == "/admin" or path.startswith("/admin/"):
        return True
    if path == "/admin-dashboard" or path.startswith("/admin-dashboard/"):
        return True
    if path == "/admin-logout" or path.startswith("/admin-logout/"):
        return True
    return False


class IndependentAuthMiddleware:
    """
    Maintains strictly separated Customer and Admin authentication sessions
    within Django's session store so both can be logged in simultaneously
    without mixing sessions or forcing logout.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        session = request.session

        # 1. Load isolated slots
        customer_user = _load_user_from_slot(session, CUSTOMER_SESSION_KEY, forbid_staff=True)
        admin_user = _load_user_from_slot(session, ADMIN_SESSION_KEY, require_staff=True)

        # 2. Backward-compatibility: adopt legacy Django AuthenticationMiddleware user
        #    (e.g. if someone logged in directly via /admin/login/).
        legacy_user = getattr(request, "user", AnonymousUser())
        if legacy_user and legacy_user.is_authenticated:
            if _is_staff_user(legacy_user) and not admin_user.is_authenticated:
                admin_user = legacy_user
                session[ADMIN_SESSION_KEY] = {
                    "user_id": legacy_user.pk,
                    "backend": getattr(legacy_user, "backend", None) or DEFAULT_BACKEND,
                    "hash": legacy_user.get_session_auth_hash(),
                }
            elif not _is_staff_user(legacy_user) and not customer_user.is_authenticated:
                customer_user = legacy_user
                session[CUSTOMER_SESSION_KEY] = {
                    "user_id": legacy_user.pk,
                    "backend": getattr(legacy_user, "backend", None) or DEFAULT_BACKEND,
                    "hash": legacy_user.get_session_auth_hash(),
                }

        request.customer_user = customer_user
        request.admin_user = admin_user

        # 3. Assign request.user based on portal boundary:
        #    - /admin/, /admin-dashboard/, /admin-logout/ -> admin_user
        #    - ALL customer-facing pages (including /admin-login/ template chrome) -> customer_user
        path = request.path
        if _is_admin_backend_path(path):
            request.user = admin_user
        else:
            request.user = customer_user

        response = self.get_response(request)

        # 4. Track the customer's last visited HTML GET page so "Go to Website"
        #    from Admin returns them right back where they left off.
        if (
            request.method == "GET"
            and response.status_code == 200
            and "text/html" in response.get("Content-Type", "")
            and not _is_admin_backend_path(path)
        ):
            full_path = request.get_full_path()
            if is_safe_customer_return_url(full_path, request):
                if session.get(CUSTOMER_LAST_URL_KEY) != full_path:
                    session[CUSTOMER_LAST_URL_KEY] = full_path

        return response
