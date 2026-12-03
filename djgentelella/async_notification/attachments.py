"""Who may read an :class:`~djgentelella.async_notification.models.AttachedFile`:
one rule for the preview views and for the images an email carries."""

from djgentelella.scoped import has_object_perm


def _model_perm(model, action):
    return '%s.%s_%s' % (model._meta.app_label, action, model._meta.model_name)


def _has_model_perm(user, obj, *actions):
    """Whether ``user`` has one of ``actions`` on the model of ``obj``,
    asked without and with the object (object permission backends)."""
    for action in actions:
        perm = _model_perm(type(obj), action)
        if has_object_perm(user, perm, obj):
            return True
    return False


#: The models whose inline images every user of the module sees: a
#: notification or newsletter rendered from a template shows its images.
SHARED_IMAGE_MODELS = frozenset(('emailtemplate', 'newslettertemplate'))


def can_read_attachment(user, attached):
    """Whether ``user`` may download ``attached``.

    An upload not linked yet (``object_id=0``) is its uploader's; one without
    an uploader (created by code) needs ``change`` on its model. The inline
    images of a template are part of the bodies every author and viewer of
    the module sees. Any other file -- the attachment of a notification, an
    image of its body -- needs ``view`` or ``change`` on its object.
    """
    if not attached.object_id:
        if attached.uploaded_by_id is not None:
            return attached.uploaded_by_id == user.pk
        model = attached.content_type.model_class()
        return model is not None and user.has_perm(_model_perm(model, 'change'))
    if attached.is_inline and attached.content_type.model in SHARED_IMAGE_MODELS:
        return True
    model = attached.content_type.model_class()
    if model is None:
        return False
    obj = model._base_manager.filter(pk=attached.object_id).first()
    return obj is not None and _has_model_perm(user, obj, 'view', 'change')
