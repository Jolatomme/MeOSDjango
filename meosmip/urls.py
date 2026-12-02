from django.urls import path

from . import views

app_name = 'meosmip'

urlpatterns = [
    path('', views.mip_updates, name='updates'),
    path('<str:api_key>/', views.mip_updates, name='updates_key'),
]
