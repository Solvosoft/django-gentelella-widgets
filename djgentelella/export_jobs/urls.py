from django.urls import path

from djgentelella.export_jobs import views

urlpatterns = [
    path('export-jobs/', views.job_list, name='gt_export_jobs'),
    path('export-jobs/<int:pk>/', views.job_state, name='gt_export_job'),
    path('export-jobs/<int:pk>/file/', views.job_file, name='gt_export_job_file'),
    path('export-jobs/<int:pk>/delete/', views.job_delete, name='gt_export_job_delete'),
]
