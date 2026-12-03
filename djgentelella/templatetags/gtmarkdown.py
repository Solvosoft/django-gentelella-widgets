"""``{{ text|markdown }}``: Markdown shown as cleaned HTML
(:func:`djgentelella.markdown.render_markdown`)."""

from django import template

from djgentelella.markdown import render_markdown

register = template.Library()


@register.filter(name='markdown')
def markdown_filter(text):
    """The cleaned HTML of a Markdown text."""
    return render_markdown(text)
