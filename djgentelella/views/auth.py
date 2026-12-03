from django.contrib.auth import views
from django.contrib.auth.views import LoginView, LogoutView


class GentelellaLoginView(LoginView):
    """The login page."""

    #: Public (:func:`djgentelella.public.is_public_view`).
    gt_public = True
    template_name = 'gentelella/registration/login.html'


class GentelellaLogoutView(LogoutView):
    """The logout page."""

    gt_public = True
    http_method_names = ['get', 'post', 'options']
    template_name = 'gentelella/registration/logout.html'


class PasswordChangeView(views.PasswordChangeView):
    """``change-password.html`` is the name the URL always asked for, and only
    a project had; the package ships ``password_change_form.html``."""

    def get_template_names(self):
        return ['gentelella/registration/change-password.html',
                'gentelella/registration/password_change_form.html']
