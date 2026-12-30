from .state import current_settings


class BusinessSettingsMiddleware:
    """Load the business settings at most once per request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = current_settings.set({})
        try:
            return self.get_response(request)
        finally:
            current_settings.reset(token)
