from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


def company_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.company is None:
            return redirect("accounts:choose_company")
        return view(request, *args, **kwargs)
    return wrapped
