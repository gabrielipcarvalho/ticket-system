"""Brand values shared by the template context processor and outgoing emails."""
from django.conf import settings


def get_brand_context() -> dict[str, str]:
    """Return the configured brand values (see BRAND_* settings)."""
    return {
        "site_name": settings.BRAND_SITE_NAME,
        "company_name": settings.BRAND_COMPANY_NAME,
        "product_name": settings.BRAND_PRODUCT_NAME,
        "tagline": settings.BRAND_TAGLINE,
        "support_email": settings.BRAND_SUPPORT_EMAIL,
        "logo_path": settings.BRAND_LOGO_PATH,
        "favicon_path": settings.BRAND_FAVICON_PATH,
    }
