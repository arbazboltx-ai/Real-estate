from django.contrib import admin

from .models import Communication, Document, Note

for model in (Note, Communication, Document):
    admin.site.register(model)
