from rest_framework import generics, serializers
from rest_framework.response import Response

from core.kernel.api import HasPerm, has_perm
from core.kernel.registry import settings_sections

from . import service

# بخشی که مجوز خودش را دارد و با settings.manage باز نمی‌شود (اتصال بیرونی، 6.10:
# روشن‌کردنش فقط با integrations.manage است و فرم آن در صفحه‌ی خودش است)
SECTION_PERMISSIONS = {"integrations": "integrations.manage"}


class SectionInfoSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()


class SectionListView(generics.ListAPIView):
    """فهرست بخش‌های صفحه‌ی تنظیمات، به ترتیب اعلام."""

    permission_classes = [HasPerm]
    perms = {"*": "settings.manage"}
    serializer_class = SectionInfoSerializer
    pagination_class = None

    def get_queryset(self):
        from core.licensing.service import module_enabled

        # بخش ماژولی که در لایسنس نیست دیده نمی‌شود؛ بخش با مجوز جدا فقط برای دارنده‌ی همان مجوز
        return [
            s
            for s in settings_sections()
            if module_enabled(service.module_of(s.code)) and (s.code not in SECTION_PERMISSIONS or has_perm(self.request.user, SECTION_PERMISSIONS[s.code]))
        ]


class SectionView(generics.GenericAPIView):
    """خواندن و ذخیره‌ی یک بخش. برای هر بخش اعلام‌شده یک زیرکلاس با serializer همان بخش ساخته می‌شود (urls.py)."""

    permission_classes = [HasPerm]
    perms = {"*": "settings.manage"}
    section: str

    def get(self, request):
        return Response(self.get_serializer(service.read(self.section)).data)

    def put(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(self.get_serializer(service.write(request, self.section, serializer.validated_data)).data)


def section_view(code: str):
    name = "".join(part.title() for part in code.split("-")) + "SettingsView"
    # نمای هر بخش به برنامه‌ی اعلام‌کننده‌اش نسبت داده می‌شود تا HasPerm لایسنس ماژول آن را هم بسنجد.
    attrs = {
        "section": code,
        "serializer_class": service.serializer_class(code),
        "__module__": service.section(code).serializer.rsplit(".", 1)[0],
        "perms": {"*": SECTION_PERMISSIONS.get(code, "settings.manage")},
    }
    return type(name, (SectionView,), attrs)
