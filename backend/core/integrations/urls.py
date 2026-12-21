from django.urls import path

from . import external, views

# مدیریت اتصال (نشستی + integrations.manage) زیر /api/integrations/
management = [
    path("config/", views.IntegrationConfigView.as_view(), name="integrations-config"),
    path("options/", views.IntegrationOptionsView.as_view(), name="integrations-options"),
    path("keys/", views.ApiKeyListCreateView.as_view(), name="integrations-keys"),
    path("keys/<int:pk>/revoke/", views.ApiKeyRevokeView.as_view(), name="integrations-key-revoke"),
    path("keys/<int:pk>/rotate/", views.ApiKeyRotateView.as_view(), name="integrations-key-rotate"),
    path("destinations/", views.WebhookDestinationListCreateView.as_view(), name="integrations-destinations"),
    path("destinations/<int:pk>/", views.WebhookDestinationDetailView.as_view(), name="integrations-destination"),
    path("destinations/<int:pk>/rotate-secret/", views.WebhookDestinationRotateSecretView.as_view(), name="integrations-destination-rotate-secret"),
    path("deliveries/", views.WebhookDeliveryListView.as_view(), name="integrations-deliveries"),
    path("deliveries/<int:pk>/resend/", views.WebhookDeliveryResendView.as_view(), name="integrations-delivery-resend"),
    path("calls/", views.ExternalCallListView.as_view(), name="integrations-calls"),
    path("calls/<int:pk>/resend/", views.ExternalCallResendView.as_view(), name="integrations-call-resend"),
]

# سطح بیرونی جدا زیر /api/v1/ (کلید API؛ قرارداد نرم‌افزارهای دیگر)
v1 = [
    path("ping/", external.PingView.as_view(), name="v1-ping"),
    path("processes/", external.ProcessListView.as_view(), name="v1-processes"),
    path("processes/<str:code>/", external.ProcessDetailView.as_view(), name="v1-process"),
    path("processes/<str:code>/requests/", external.ProcessRequestCreateView.as_view(), name="v1-process-requests"),
    path("requests/", external.RequestListView.as_view(), name="v1-requests"),
    path("requests/<int:pk>/", external.RequestDetailView.as_view(), name="v1-request"),
    path("forms/", external.FormListView.as_view(), name="v1-forms"),
    path("forms/<str:code>/", external.FormDetailView.as_view(), name="v1-form"),
    path("forms/<str:code>/submissions/", external.FormSubmissionCreateView.as_view(), name="v1-form-submissions"),
    path("submissions/<int:pk>/", external.SubmissionDetailView.as_view(), name="v1-submission"),
]

urlpatterns = management
