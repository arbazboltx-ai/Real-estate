def company(request):
    user = getattr(request, "user", None)
    companies = []
    if user is not None and user.is_authenticated:
        companies = [m.company for m in user.memberships.select_related("company")]
    return {"current_company": getattr(request, "company", None), "my_companies": companies}
