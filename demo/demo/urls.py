"""demo URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

from demoapp.urls import urlpatterns as demourls
from djgentelella.urls import urlpatterns as djgentelellaurls

from .dashboad import show_top_counts
from .views import add_view_select, home, logeado, serve_static

urlpatterns = djgentelellaurls + [
    path('admin/', admin.site.urls),
    path('', home, name='home'),
    path('logueado', logeado),
    path('dashboard', show_top_counts, name='dashboard'),
    path('add_view_select', add_view_select, name='add_view_select'),
    path('blog/', include('djgentelella.blog.urls')),
    path('async_notification/', include('djgentelella.async_notification.urls')),
    path('i18n/', include('django.conf.urls.i18n')),
] + demourls + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

if settings.DO_STATIC:
    urlpatterns += [
        re_path(r'^static/(?P<path>.*)$', serve_static),
    ]
