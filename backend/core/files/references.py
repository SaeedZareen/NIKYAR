"""
ارجاع واقعی به فایل ذخیره‌شده: مقدار دقیق فیلدهای فایل‌دار (پیوست، صدا، امضا) در داده‌ی ثبت/درخواست،
فایل‌های خود تعریف فرم، اطلاعات تکمیلی پرونده و فیلدهای فایل تنظیمات.

جست‌وجوی متنی شناسه در JSON فقط پیش‌پالایش نامزدهاست تا همه‌ی ردیف‌ها خوانده نشوند؛ تصمیم با
ساختار تعریف فرم گرفته می‌شود. پس تایپ کردن شناسه‌ی فایل دیگری در متن یادداشت، ارجاع نیست و
دسترسی نمی‌دهد، و اشاره‌ی شناسه در سوابق تغییرات هم فایل را برای همیشه نگه نمی‌دارد.
"""

from django.db.models import TextField
from django.db.models.functions import Cast


def _candidates(queryset, field: str, file_id):
    """ردیف‌هایی که متن JSONشان شناسه را دارد؛ نامزد ارجاع‌اند، نه خود ارجاع."""
    return queryset.annotate(_text=Cast(field, TextField())).filter(_text__icontains=str(file_id))


def _data_references(definition, data, file_id) -> bool:
    from core.forms import engine

    return str(file_id) in engine.file_ids(definition or {}, data or {})


def submission_references(queryset, file_id) -> bool:
    """آیا ثبتی از این مجموعه، فایل را در فیلد فایل‌دار خودش نگه می‌دارد؟"""
    for submission in _candidates(queryset.select_related("version"), "data", file_id):
        try:
            if _data_references(submission.version.definition, submission.data, file_id):
                return True
        except (KeyError, TypeError, AttributeError):
            continue  # تعریف/داده‌ی ناسازگار ارجاع ثابت نمی‌کند و دسترسی نمی‌دهد
    return False


def referencing_versions(file_id, versions=None):
    """نسخه‌های فرمی که تعریفشان واقعاً فایل را نگه می‌دارد (تصویر یا فایل راهنما)."""
    from core.forms import engine
    from core.forms.models import FormVersion

    versions = FormVersion.objects.all() if versions is None else versions
    for version in _candidates(versions, "definition", file_id):
        try:
            if str(file_id) in engine.definition_file_ids(version.definition or {}):
                yield version
        except (KeyError, TypeError, AttributeError):
            continue


def definition_references(file_id, versions=None) -> bool:
    return next(referencing_versions(file_id, versions), None) is not None


def referencing_requests(queryset, file_id):
    """درخواست‌هایی که فایل را در فیلد فایل‌دار فرم فرایندشان نگه می‌دارند."""
    for request in _candidates(queryset.select_related("version__form_version"), "data", file_id):
        form_version = request.version.form_version if request.version_id else None
        if form_version is None:
            continue
        try:
            if _data_references(form_version.definition, request.data, file_id):
                yield request
        except (KeyError, TypeError, AttributeError):
            continue


def request_references(queryset, file_id) -> bool:
    return next(referencing_requests(queryset, file_id), None) is not None


def extra_definitions(code: str) -> list[dict]:
    """تعریف همه‌ی نسخه‌های فرم فیلدهای دلخواه؛ مقدار قدیمی با تعریف نسخه‌ی خودش سنجیده می‌شود."""
    from core.forms.models import Form, FormVersion

    return list(FormVersion.objects.filter(form__code=code, form__purpose=Form.Purpose.FIELDS).values_list("definition", flat=True))


def extra_references(queryset, file_id, definitions=None, field: str = "extra") -> bool:
    """آیا اطلاعات تکمیلی رکوردی از این مجموعه، فایل را در فیلد فایل‌دار نگه می‌دارد؟"""
    definitions = definitions or []
    if not definitions:
        return False
    for record in _candidates(queryset, field, file_id):
        for definition in definitions:
            try:
                if _data_references(definition, getattr(record, field), file_id):
                    return True
            except (KeyError, TypeError, AttributeError):
                continue
    return False


def settings_references(file_id) -> bool:
    """آیا فیلد فایلِ بخشی از تنظیمات (مثل لوگوی سازمان) به این فایل اشاره می‌کند؟"""
    from core.kernel.registry import settings_sections
    from core.settings import service as settings_service

    from .fields import FileRefField

    for spec in settings_sections():
        if not spec.serializer:
            continue
        fields = settings_service.serializer_class(spec.code)().fields
        file_fields = [name for name, field in fields.items() if isinstance(field, FileRefField)]
        if not file_fields:
            continue
        values = settings_service.read(spec.code)
        if any(str(values.get(name) or "") == str(file_id) for name in file_fields):
            return True
    return False


# ─── جدول ارجاع (بسته‌ی اصلاحی ۱۵، DB-02) ───
# ارجاع واقعی هر رکورد در FileReference نگه داشته می‌شود و با signal ذخیره‌ی رکورد صاحب
# هم‌سان می‌شود؛ آزادسازی و دسترسی فایل با پرس‌وجوی ایندکس‌دار روی همین جدول سنجیده می‌شوند،
# نه پویش متنی JSONها. توابع پویش بالا فقط برای راستی‌آزمایی یتیم قدیمی پیش از حذف می‌مانند.

import uuid as _uuid

# صاحب‌های JSON هسته: برچسب مدل ← (نوع صاحب، فیلد JSON). صاحب ماژول را خود ماژول با
# nikyar_file_owners اعلام می‌کند (بسته‌ی ۱۶) و هسته نام هیچ ماژولی را نمی‌شناسد.
_CORE_JSON_OWNERS = {
    "forms.submission": ("submission", "data", ""),
    "workflow.request": ("request", "data", ""),
    "forms.formversion": ("form_version", "definition", ""),
    "settings.settingsvalue": ("settings", "values", ""),
}


def _json_owners() -> dict[str, tuple[str, str, str]]:
    """برچسب مدل ← (نوع صاحب، فیلد JSON، کد فیلدهای دلخواه) برای هسته و ماژول‌های اعلام‌کننده."""
    from core.kernel.registry import file_owners

    owners = dict(_CORE_JSON_OWNERS)
    for spec in file_owners():
        if spec.json_field:
            owners[spec.model.lower()] = (spec.owner_type, spec.json_field, spec.custom_fields_code)
    return owners


def _valid_ids(ids) -> set[str]:
    valid = set()
    for value in ids or []:
        try:
            valid.add(str(_uuid.UUID(str(value))))
        except (ValueError, AttributeError, TypeError):
            continue
    return valid


def _owner_entries(instance) -> list[tuple[str, str, set[str]]]:
    """(نوع صاحب، شناسه‌ی صاحب، شناسه‌ی فایل‌ها) برای یک رکورد؛ خالی یعنی این رکورد صاحب ارجاع نیست."""
    from django.db import models as dj_models

    from core.forms import engine

    from .models import StoredFile

    label = instance._meta.label_lower
    entries: list[tuple[str, str, set[str]]] = []
    try:
        if label == "forms.submission":
            entries.append(("submission", str(instance.pk), _valid_ids(engine.file_ids(instance.version.definition, instance.data))))
        elif label == "workflow.request":
            form_version = instance.version.form_version if instance.version_id else None
            definition = form_version.definition if form_version else {}
            entries.append(("request", str(instance.pk), _valid_ids(engine.file_ids(definition, instance.data))))
        elif label == "forms.formversion":
            entries.append(("form_version", str(instance.pk), _valid_ids(engine.definition_file_ids(instance.definition or {}))))
        elif label in _json_owners():
            owner_type, json_field, custom_code = _json_owners()[label]
            ids = set()
            for definition in extra_definitions(custom_code) if custom_code else []:
                ids |= _valid_ids(engine.file_ids(definition, getattr(instance, json_field)))
            entries.append((owner_type, str(instance.pk), ids))
        elif label == "settings.settingsvalue":
            entries.append(("settings", instance.section, _settings_file_ids(instance.section, instance.values or {})))
    except Exception:
        return []  # تعریف/داده‌ی ناسازگار: ارجاع قبلی دست نمی‌خورد تا فایل اشتباه حذف نشود
    for field in instance._meta.get_fields():
        if isinstance(field, dj_models.ForeignKey) and field.related_model is StoredFile:
            value = getattr(instance, field.attname, None)
            entries.append((f"fk:{label}.{field.name}", str(instance.pk), {str(value)} if value else set()))
    return entries


def _settings_file_ids(section: str, values: dict) -> set[str]:
    from core.kernel.registry import settings_sections
    from core.settings import service as settings_service

    from .fields import FileRefField

    if not any(spec.code == section and spec.serializer for spec in settings_sections()):
        return set()
    fields = settings_service.serializer_class(section)().fields
    return _valid_ids(values.get(name) for name, field in fields.items() if isinstance(field, FileRefField))


def sync_owner(owner_type: str, owner_id: str, file_ids: set[str]) -> None:
    from django.db import transaction

    from .models import FileReference, StoredFile

    existing = {str(pk) for pk in FileReference.objects.filter(owner_type=owner_type, owner_id=owner_id).values_list("file_id", flat=True)}
    wanted = {str(pk) for pk in StoredFile.objects.filter(pk__in=file_ids).values_list("pk", flat=True)} if file_ids else set()
    if existing == wanted:
        return
    with transaction.atomic():
        FileReference.objects.filter(owner_type=owner_type, owner_id=owner_id).delete()
        FileReference.objects.bulk_create(FileReference(file_id=file_id, owner_type=owner_type, owner_id=owner_id) for file_id in sorted(wanted))


def sync_instance(instance) -> None:
    for owner_type, owner_id, file_ids in _owner_entries(instance):
        sync_owner(owner_type, owner_id, file_ids)


def owner_ids(file_id, owner_type: str) -> list[str]:
    from .models import FileReference

    return list(FileReference.objects.filter(file_id=file_id, owner_type=owner_type).values_list("owner_id", flat=True))


def rebuild() -> int:
    """بازسازی کامل جدول ارجاع از داده‌ی موجود (مهاجرت، بازیابی و داده‌ی bulk)."""
    from django.apps import apps
    from django.db import models as dj_models
    from django.db import transaction

    from core.forms import engine
    from core.forms.models import FormVersion, Submission
    from core.settings.models import SettingsValue
    from core.workflow.models import ProcessVersion, Request

    from .models import FileReference, StoredFile

    definitions = {row_id: definition for row_id, definition in FormVersion.objects.values_list("id", "definition")}
    desired: dict[tuple[str, str], set[str]] = {}
    for version_id, definition in definitions.items():
        desired[("form_version", str(version_id))] = _valid_ids(engine.definition_file_ids(definition or {}))
    for submission_id, version_id, data in Submission.objects.values_list("id", "version_id", "data").iterator(chunk_size=1000):
        desired[("submission", str(submission_id))] = _valid_ids(engine.file_ids(definitions.get(version_id) or {}, data))
    form_version_of = dict(ProcessVersion.objects.values_list("id", "form_version_id"))
    for request_id, version_id, data in Request.objects.values_list("id", "version_id", "data").iterator(chunk_size=1000):
        definition = definitions.get(form_version_of.get(version_id)) or {}
        desired[("request", str(request_id))] = _valid_ids(engine.file_ids(definition, data))
    for section, values in SettingsValue.objects.values_list("section", "values"):
        desired[("settings", section)] = _settings_file_ids(section, values or {})
    from core.kernel.registry import file_owners

    for spec in file_owners():
        if not spec.json_field:
            continue
        try:
            model = apps.get_model(spec.model)
        except LookupError:
            continue
        extra_defs = extra_definitions(spec.custom_fields_code) if spec.custom_fields_code else []
        for record_id, value in model.objects.values_list("id", spec.json_field).iterator(chunk_size=1000):
            ids = set()
            for definition in extra_defs:
                ids |= _valid_ids(engine.file_ids(definition, value))
            desired[(spec.owner_type, str(record_id))] = ids
    for model in apps.get_models():
        for field in model._meta.get_fields():
            if isinstance(field, dj_models.ForeignKey) and field.related_model is StoredFile:
                rows = model.objects.exclude(**{f"{field.name}_id": None}).values_list("pk", f"{field.name}_id")
                for owner_pk, file_id in rows.iterator(chunk_size=1000):
                    desired[(f"fk:{model._meta.label_lower}.{field.name}", str(owner_pk))] = {str(file_id)}
    existing_files = {str(pk) for pk in StoredFile.objects.values_list("pk", flat=True)}
    rows = [
        FileReference(file_id=file_id, owner_type=owner_type, owner_id=owner_id)
        for (owner_type, owner_id), file_ids in desired.items()
        for file_id in file_ids & existing_files
    ]
    with transaction.atomic():
        FileReference.objects.all().delete()
        FileReference.objects.bulk_create(rows, batch_size=1000)
    return len(rows)


def _relevant(instance, update_fields) -> bool:
    if update_fields is None:
        return True
    label = instance._meta.label_lower
    fields = set(update_fields)
    owners = _json_owners()
    if label in owners and owners[label][1] in fields:
        return True
    from django.db import models as dj_models

    from .models import StoredFile

    return any(isinstance(field, dj_models.ForeignKey) and field.related_model is StoredFile and field.name in fields for field in instance._meta.get_fields())


def _on_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or sender._meta.label_lower in ("files.storedfile", "files.filereference", "forms.submissionuniquevalue"):
        return
    if _relevant(instance, update_fields):
        sync_instance(instance)


def _on_deleted(sender, instance, **kwargs):
    if sender._meta.label_lower in ("files.storedfile", "files.filereference", "forms.submissionuniquevalue"):
        return
    from .models import FileReference

    label = sender._meta.label_lower
    owner_types = []
    owners = _json_owners()
    if label in owners:
        owner_types.append(owners[label][0])
    from django.db import models as dj_models

    from .models import StoredFile

    owner_types += [
        f"fk:{label}.{field.name}" for field in sender._meta.get_fields() if isinstance(field, dj_models.ForeignKey) and field.related_model is StoredFile
    ]
    if owner_types:
        owner_id = instance.section if label == "settings.settingsvalue" else str(instance.pk)
        FileReference.objects.filter(owner_type__in=owner_types, owner_id=owner_id).delete()


def register() -> None:
    from django.db.models.signals import post_delete, post_save

    post_save.connect(_on_saved, dispatch_uid="files-reference-sync")
    post_delete.connect(_on_deleted, dispatch_uid="files-reference-delete")


def backfill(apps, schema_editor, owners) -> None:
    """
    پر کردن جدول ارجاع از داده‌ی موجود هنگام مهاجرت (هر برنامه صاحب‌های خودش را پر می‌کند
    تا هسته به ماژول وابسته نشود). owners: نام صاحب‌های JSON یا («fk», برچسب مدل، نام فیلد).
    """
    from core.forms import engine

    alias = schema_editor.connection.alias
    FileReference = apps.get_model("files", "FileReference")
    StoredFile = apps.get_model("files", "StoredFile")
    existing_files = {str(pk) for pk in StoredFile.objects.using(alias).values_list("pk", flat=True)}
    desired: dict[tuple[str, str], set[str]] = {}

    def definitions():
        FormVersion = apps.get_model("forms", "FormVersion")
        return {row_id: definition for row_id, definition in FormVersion.objects.using(alias).values_list("id", "definition")}

    for owner in owners:
        if isinstance(owner, tuple):  # کلید خارجی به فایل
            _, label, field_name = owner
            model = apps.get_model(*label.split("."))
            rows = model.objects.using(alias).exclude(**{f"{field_name}_id": None}).values_list("pk", f"{field_name}_id")
            for owner_pk, file_id in rows.iterator(chunk_size=1000):
                desired[(f"fk:{label}.{field_name}", str(owner_pk))] = {str(file_id)}
        elif owner == "form_version":
            for version_id, definition in definitions().items():
                desired[("form_version", str(version_id))] = _valid_ids(engine.definition_file_ids(definition or {}))
        elif owner == "submission":
            defs = definitions()
            Submission = apps.get_model("forms", "Submission")
            for row_id, version_id, data in Submission.objects.using(alias).values_list("id", "version_id", "data").iterator(chunk_size=1000):
                desired[("submission", str(row_id))] = _valid_ids(engine.file_ids(defs.get(version_id) or {}, data))
        elif owner == "request":
            defs = definitions()
            ProcessVersion = apps.get_model("workflow", "ProcessVersion")
            form_version_of = dict(ProcessVersion.objects.using(alias).values_list("id", "form_version_id"))
            Request = apps.get_model("workflow", "Request")
            for row_id, version_id, data in Request.objects.using(alias).values_list("id", "version_id", "data").iterator(chunk_size=1000):
                desired[("request", str(row_id))] = _valid_ids(engine.file_ids(defs.get(form_version_of.get(version_id)) or {}, data))
        elif isinstance(owner, str) and owner not in ("form_version", "submission", "request", "settings"):
            # صاحب JSON ماژول (مثل employee_extra مهاجرت hr/0011): مشخصاتش از اعلام خود ماژول می‌آید.
            from core.kernel.registry import file_owners

            spec = next((s for s in file_owners() if s.owner_type == owner), None)
            if spec is None or not spec.json_field:
                continue
            FormVersion = apps.get_model("forms", "FormVersion")
            extra_defs = (
                list(FormVersion.objects.using(alias).filter(form__code=spec.custom_fields_code, form__purpose="fields").values_list("definition", flat=True))
                if spec.custom_fields_code
                else []
            )
            model = apps.get_model(spec.model)
            for row_id, value in model.objects.using(alias).values_list("id", spec.json_field).iterator(chunk_size=1000):
                ids = set()
                for definition in extra_defs:
                    ids |= _valid_ids(engine.file_ids(definition, value))
                desired[(spec.owner_type, str(row_id))] = ids
        elif owner == "settings":
            SettingsValue = apps.get_model("settings", "SettingsValue")
            for section, values in SettingsValue.objects.using(alias).values_list("section", "values"):
                # مقدار فیلد فایل تنظیمات شناسه‌ی فایل موجود است؛ اشاره‌ی متنی هم‌نام فقط فایل را نگه می‌دارد (جهت امن)
                desired[("settings", section)] = {str(v) for v in (values or {}).values() if str(v) in existing_files}
    rows = [
        FileReference(file_id=file_id, owner_type=owner_type, owner_id=owner_id)
        for (owner_type, owner_id), file_ids in desired.items()
        for file_id in file_ids & existing_files
    ]
    FileReference.objects.using(alias).bulk_create(rows, batch_size=1000, ignore_conflicts=True)
