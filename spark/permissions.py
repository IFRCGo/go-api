from api.utils import is_user_ifrc

IFRC_EMAIL_DOMAIN = "@ifrc.org"


def is_spark_ifrc_user(user) -> bool:
    """Client rule: supplier and price are shown to superusers, IFRC admins and @ifrc.org users only."""
    if not user or not user.is_authenticated:
        return False
    # Superuser or the ifrc_admin permission (IFRC Admins group)
    if is_user_ifrc(user):
        return True
    # Username, not email: it is the email verified at sign-up, and users can change their email without verification
    return (user.username or "").strip().lower().endswith(IFRC_EMAIL_DOMAIN)
