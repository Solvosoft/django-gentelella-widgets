from djgentelella.async_notification.models import NewsLetter, NewsLetterTemplate
from djgentelella.groute import register_lookups
from djgentelella.views.select2autocomplete import BaseSelect2View


@register_lookups(prefix='newslettertemplate',
                  basename='newslettertemplatebasename')
class NewsLetterTemplateSelect2View(BaseSelect2View):
    """Lookup of newsletter templates by title, the newest first."""

    model = NewsLetterTemplate
    fields = ['title']
    order_by = '-created_at'


@register_lookups(prefix='newsletter',
                  basename='newsletterbasename')
class NewsLetterSelect2View(BaseSelect2View):
    """Lookup of newsletters by subject, the newest first."""

    model = NewsLetter
    fields = ['subject']
    order_by = '-created_at'
