from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect


class CompanyRequiredMixin(LoginRequiredMixin):
    """Requires a logged-in user with a selected company, and scopes data to it."""

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and request.company is None:
            return redirect("accounts:choose_company")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return super().get_queryset().filter(company=self.request.company)


class CompanyFormMixin:
    """For create/update views: limits related-record dropdowns to the current company
    and stamps new records with it."""

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["company"] = self.request.company
        return kwargs

    def form_valid(self, form):
        form.instance.company = self.request.company
        return super().form_valid(form)


class CompanyScopedForm:
    """Mixin for ModelForms. Every ForeignKey to a company-scoped model only offers
    records from the given company, so users can't link to another company's data."""

    def __init__(self, *args, company=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.company = company
        for field in self.fields.values():
            queryset = getattr(field, "queryset", None)
            if queryset is not None and hasattr(queryset.model, "company"):
                field.queryset = queryset.filter(company=company)
                # Let the frontend turn FK dropdowns into searchable comboboxes.
                field.widget.attrs["data-combobox"] = "1"
