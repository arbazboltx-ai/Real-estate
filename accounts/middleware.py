from .models import Company

SESSION_KEY = "company_id"


class CurrentCompanyMiddleware:
    """Sets request.company to the company the user picked, if they are still a member.

    Membership is re-checked on every request, so removing a user's membership
    takes effect immediately.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.company = None
        if request.user.is_authenticated:
            company_id = request.session.get(SESSION_KEY)
            if company_id:
                request.company = (
                    Company.objects.filter(pk=company_id, memberships__user=request.user).first()
                )
                if request.company is None:
                    request.session.pop(SESSION_KEY, None)
        return self.get_response(request)
