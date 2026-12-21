from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.kernel.api import HasPerm, error_body
from core.kernel.validators import fa_digits

from . import service


def _public(response: Response) -> Response:
    """سرآیندهای مسیر عمومی: نمایه نشود، ارجاع‌دهنده کد را لو ندهد، کوکی نشست ساخته نشود."""
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "no-referrer"
    response["Cache-Control"] = "no-store"
    return response


def _throttled(wait: int) -> Response:
    minutes = max(1, (wait + 59) // 60)
    body = error_body(f"تعداد تلاش‌های ناموفق زیاد بود؛ حدود {fa_digits(minutes)} دقیقه بعد دوباره تلاش کنید.", "throttled")
    response = Response(body, status=status.HTTP_429_TOO_MANY_REQUESTS)
    response["Retry-After"] = str(wait)
    return _public(response)


class TrackInputSerializer(serializers.Serializer):
    code = serializers.CharField(label="کد پیگیری", max_length=60)


class TrackSerializer(serializers.Serializer):
    org_name = serializers.CharField()
    logo_url = serializers.CharField()
    process_title = serializers.CharField()
    number = serializers.CharField()
    submitted_at = serializers.DateTimeField(allow_null=True)
    status = serializers.CharField()
    status_label = serializers.CharField()
    updated_at = serializers.DateTimeField()


class TrackView(APIView):
    """پیگیری عمومی درخواست با کد متقاضی (بی ورود)؛ پاسخ ناموفق در همه‌ی حالت‌ها یکسان است."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(request=TrackInputSerializer, responses=TrackSerializer)
    def post(self, request):
        if wait := service.success_wait(request):
            return _throttled(wait)
        code = str(request.data.get("code", "")) if isinstance(request.data, dict) else ""
        found = service.track(code)
        if found is None:
            if wait := service.fail_wait(request):
                return _throttled(wait)
            service.record_attempt(request, success=False)
            body = error_body("درخواستی با این کد پیگیری پیدا نشد. کد را بررسی کنید و دوباره تلاش کنید.", "not_found")
            return _public(Response(body, status=status.HTTP_404_NOT_FOUND))
        service.record_attempt(request, success=True)
        return _public(Response(TrackSerializer(found).data))


class VerifySerializer(serializers.Serializer):
    org_name = serializers.CharField()
    logo_url = serializers.CharField()
    document_type = serializers.CharField()
    number = serializers.CharField()
    issued_on = serializers.DateField(allow_null=True)
    validity = serializers.CharField()
    validity_label = serializers.CharField()
    limitation = serializers.CharField()


class VerifyView(APIView):
    """اصالت سند چاپی با نشانه‌ی QR (بی ورود)؛ فقط نوع و شماره و تاریخ و وضعیت اعتبار."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses=VerifySerializer)
    def get(self, request, token):
        if wait := service.success_wait(request):
            return _throttled(wait)
        found = service.verify(token)
        if found is None:
            if wait := service.fail_wait(request):
                return _throttled(wait)
            service.record_attempt(request, success=False)
            body = error_body("سندی با این نشانه پیدا نشد.", "not_found")
            return _public(Response(body, status=status.HTTP_404_NOT_FOUND))
        service.record_attempt(request, success=True)
        return _public(Response(VerifySerializer(found).data))


class DocumentQrSerializer(serializers.Serializer):
    url = serializers.CharField(help_text="نشانی QR اصالت؛ خالی یعنی چاپ نمی‌شود و دلیل در reason است")
    reason = serializers.CharField()


class DocumentQrView(APIView):
    """
    نشانی QR اصالت برای برگه‌ی چاپ سند کاربر واردشده (request/submission/letter).
    POST صدور نسخه‌ی تازه (قبلی‌ها باطل)، DELETE ابطال همه‌ی نشانه‌های سند.
    """

    permission_classes = [HasPerm]
    perms = {"*": None}

    def _result(self, result: dict) -> Response:
        if result.pop("missing", False):
            raise NotFound()
        return Response(DocumentQrSerializer(result).data)

    @extend_schema(responses=DocumentQrSerializer)
    def get(self, request, kind, subject_id):
        return self._result(service.document_qr(request.user, kind, subject_id))

    @extend_schema(request=None, responses=DocumentQrSerializer)
    def post(self, request, kind, subject_id):
        return self._result(service.document_qr(request.user, kind, subject_id, reissue=True))

    @extend_schema(request=None, responses={204: None})
    def delete(self, request, kind, subject_id):
        service.revoke_document(request.user, kind, subject_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
