import logging

from django.apps import apps
from django.conf import settings
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.urls import include, path, re_path
from django.views.decorators.cache import cache_page
from django.views.i18n import JavaScriptCatalog
from rest_framework.routers import DefaultRouter

from djgentelella.chunked_upload.views import (
    ChunkedUploadCompleteView,
    ChunkedUploadView,
    PDFChunkedUploadCompleteView,
    PDFChunkedUploadView,
)
from djgentelella.datasources.urls import urlpatterns as datasources_urls
from djgentelella.firmador_digital import views as firmador_digital
from djgentelella.notification.base import (
    NotificacionAPIView,
    NotificationViewSet,
    notification_list_view,
)
from djgentelella.permission_management import views as permissions
from djgentelella.translations.urls import urlpatterns as translations_urls
from djgentelella.views import lovs
from djgentelella.views.dynamic import dynamic_action_view, lov_view
from djgentelella.views.flags import FlagIconView, FlagSpriteView
from djgentelella.views.geocoding import geocode_view
from djgentelella.views.markdown import markdown_preview_view
from djgentelella.voice.views import VoiceTranscribeView
from djgentelella.widgets.helper import HelperWidgetView
from djgentelella.wysiwyg import views as wysiwyg

from .feedback.urls import urlpatterns as feedback_urls
from .groute import routes
from .history.api import HistoryViewSet
from .public import public_view
from .pwa.urls import urlpatterns as pwa_urls
from .search.urls import urlpatterns as search_urls
from .templatetags.gtsettings import get_version
from .theme.urls import urlpatterns as theme_urls
from .trash.api import TrashViewSet
from .views import auth

logger = logging.getLogger(__name__)

auth_urls = [
    path('accounts/login/', auth.GentelellaLoginView.as_view(), name='login'),
    path('accounts/logout/', auth.GentelellaLogoutView.as_view(), name='logout'),
    path(
        'accounts/password_change/',
        auth.PasswordChangeView.as_view(),
        name='password_change',
    ),
    path(
        'accounts/password_change/done/',
        auth_views.PasswordChangeDoneView.as_view(
            template_name='gentelella/registration/password_change_done.html'
        ),
        name='password_change_done',
    ),
    path(
        'accounts/password_reset/',
        public_view(auth_views.PasswordResetView.as_view(
            email_template_name='gentelella/registration/password_reset_email.html',
            subject_template_name='gentelella/registration/password_reset_subject.txt',
            html_email_template_name='gentelella/registration/'
            + 'password_reset_email.html',
            template_name='gentelella/registration/password_reset_form.html',
        )),
        name='password_reset',
    ),
    path(
        'accounts/password_reset/done/',
        public_view(auth_views.PasswordResetDoneView.as_view(
            template_name='gentelella/registration/password_reset_done.html'
        )),
        name='password_reset_done',
    ),
    path(
        'accounts/reset/<uidb64>/<token>/',
        public_view(auth_views.PasswordResetConfirmView.as_view(
            template_name='gentelella/registration/password_reset_confirm.html'
        )),
        name='password_reset_confirm',
    ),
    path(
        'accounts/reset/done/',
        public_view(auth_views.PasswordResetDoneView.as_view(
            template_name='gentelella/registration/reset_done.html'
        )),
        name='password_reset_complete',
    ),
]
wysiwyg_urls = [
    re_path(
        '^u_image$', login_required(wysiwyg.image_upload), name='tinymce_upload_image'
    ),
    re_path(
        '^u_video$', login_required(wysiwyg.video_upload), name='tinymce_upload_video'
    ),
]

voice_urls = [
    # No login_required here: the view answers 403 json itself, because the
    # caller is the widget's fetch() and a redirect to the login page would come
    # back as html it cannot parse.
    path('voice/transcribe/', VoiceTranscribeView.as_view(), name='voice_transcribe'),
]


def import_module_app_gt(app, name):
    """Import ``<app>.<name>`` if the app ships one, ignoring it if not.

    Most apps have no ``gtcharts``/``gtmaps``/... module, so a miss is the
    normal case and cannot be an error. It is logged all the same: when the
    module *does* exist but fails on an import of its own, the registration
    disappears with no other trace, and the developer only sees a 404 on a
    chart or a map they are sure they registered.
    """
    try:
        __import__(app + '.' + name)
    except ModuleNotFoundError as e:
        logger.debug('No %s.%s registered (%s)', app, name, e)


for app in settings.INSTALLED_APPS:
    import_module_app_gt(app, 'gtcharts')
    import_module_app_gt(app, 'gtselects')
    import_module_app_gt(app, 'gttimeline')
    import_module_app_gt(app, 'gtstorymap')
    import_module_app_gt(app, 'gtstoryline')
    import_module_app_gt(app, 'gtmaps')
    import_module_app_gt(app, 'gtlovs')

router = DefaultRouter()
router.register('notificationtableview', NotificationViewSet, 'api-notificationtable')
router_trash = DefaultRouter()
router_trash.register('api_trash', TrashViewSet, basename='api-trash')
history_router = DefaultRouter()
history_router.register('api_history', HistoryViewSet, basename='api-history')


base_urlpatterns = [
    re_path('gtapis/', include(routes.urls)),
    path('flags/sprite.svg', FlagSpriteView.as_view(), name='flag_sprite'),
    # The pattern is the whitelist: no slash and no dot can reach the lookup,
    # which is a dict of the sprite's symbols anyway.
    re_path(
        r'^flags/(?P<code>[a-z]{2,5}(?:-[a-z]{2,3})?)\.svg$',
        FlagIconView.as_view(),
        name='flag_icon',
    ),
    path('djgentelella/upload/', ChunkedUploadView.as_view(), name='upload_file_view'),
    path(
        'djgentelella/upload/done/',
        ChunkedUploadCompleteView.as_view(),
        name='upload_file_done',
    ),
    path(
        'djgentelella/upload/pdf/',
        PDFChunkedUploadView.as_view(),
        name='upload_pdf_view',
    ),
    path(
        'djgentelella/upload/pdf/done/',
        PDFChunkedUploadCompleteView.as_view(),
        name='upload_pdf_done',
    ),
    re_path(
        # Anchored: without the ^ it also answered .../admin/djgentelella/help/.
        r'^help/(?P<pk>\d+)?',
        HelperWidgetView.as_view(
            {'get': 'list', 'post': 'create', 'put': 'update', 'delete': 'destroy'}
        ),
        name='help',
    ),
    re_path(
        r'^notification/(?P<pk>\d+)?$',
        NotificacionAPIView.as_view(
            {'get': 'list', 'put': 'update', 'delete': 'destroy'}
        ),
        name='notifications',
    ),
    re_path('^notification/list/$', notification_list_view, name='notification_list'),
    path('tableapi/', include(router.urls)),
    path(
        'update_config/',
        firmador_digital.update_signature_settings,
        name='signature_config',
    ),
    path('api/trash/', include(router_trash.urls)),
    path('api/history/', include(history_router.urls)),
    path('gtapis/dynamic/', dynamic_action_view, name='gt-dynamic-action'),
    path('gtapis/lov/<str:name>/', lov_view, name='gt-lov'),
    path('gt-lovs/', lovs.lov_index, name='gt_lovs'),
    path('gt-lovs/add/', lovs.lov_edit, name='gt_lovs_add'),
    path('gt-lovs/<int:pk>/', lovs.lov_edit, name='gt_lovs_edit'),
    path('gt-lovs/<int:pk>/delete/', lovs.lov_delete, name='gt_lovs_delete'),
    path('gt-lovs/export/', lovs.lov_export, name='gt_lovs_export'),
    path('gt-lovs/import/', lovs.lov_import, name='gt_lovs_import'),
    path('gtapis/markdown/preview/', markdown_preview_view,
         name='gt-markdown-preview'),
    path('gtapis/geocode/', geocode_view, name='gt-geocode'),
]

permission_management_urls = [
    path(
        'permissionsmanagement/<int:pk>',
        permissions.get_permissions,
        name='permission_view_list',
    ),
    path(
        'permissionsmanagement/list',
        permissions.get_permission_list,
        name='permissionsmanagement-list',
    ),
    path(
        'permissionsmanagement/save',
        permissions.save_permcategorymanagement,
        name='permcategorymanagement-save',
    ),
]

urlpatterns = (
    auth_urls
    + base_urlpatterns
    + wysiwyg_urls
    + voice_urls
    + permission_management_urls
    + datasources_urls
    + search_urls
    + theme_urls
    + feedback_urls
    + pwa_urls
    + translations_urls
)

# djgentelella.flows is an app of its own: its views import its models, which
# exist only when it is installed.
if apps.is_installed('djgentelella.flows'):
    from djgentelella.flows.urls import urlpatterns as flows_urls

    urlpatterns += flows_urls

if settings.DEBUG:
    urlpatterns += [
        path('djsi18n/', public_view(JavaScriptCatalog.as_view()),
             name='djgentelella-js-catalog'),
    ]
else:
    urlpatterns += [
        path(
            'djsi18n/',
            public_view(cache_page(86400, key_prefix='djsi18n-%s' % get_version())(
                JavaScriptCatalog.as_view()
            )),
            name='djgentelella-js-catalog',
        ),
    ]

# djgentelella.designs is an app of its own: its pages and endpoints exist only
# when it is installed (it brings a model, so importing it otherwise fails).
if apps.is_installed('djgentelella.export_jobs'):
    # Optional app: importing its views needs its models.
    from djgentelella.export_jobs.urls import (  # noqa: PLC0415 -- optional app
        urlpatterns as export_jobs_urls,
    )
    urlpatterns += export_jobs_urls

if apps.is_installed('djgentelella.designs'):
    from djgentelella.designs.urls import urlpatterns as designs_urls

    urlpatterns += designs_urls
