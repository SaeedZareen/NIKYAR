from django.urls import path

from . import views

urlpatterns = [
    path("track/", views.TrackView.as_view(), name="public-track"),
    path("verify/<str:token>/", views.VerifyView.as_view(), name="public-verify"),
    path("document/<str:kind>/<int:subject_id>/", views.DocumentQrView.as_view(), name="public-document"),
]
