"""پوشاندن داده‌ی حساس ردیف‌های گذشته‌ی سوابق تغییرات (بسته‌ی اصلاحی ۱۳).

شبا، شماره‌ی حساب و کارت، کد ملی و مانند آن که پیش از این کامل در AuditLog نشسته بودند
با چهار رقم آخر جایگزین می‌شوند؛ اصلاح فقط آینده را نمی‌بندد. پوشاندن تکرارپذیر است.
"""

from django.db import migrations

from core.audit.masking import mask_changes, mask_object_repr


def mask_past_rows(apps, schema_editor):
    AuditLog = apps.get_model("audit", "AuditLog")
    alias = schema_editor.connection.alias
    changed = []
    for log in AuditLog.objects.using(alias).all().iterator(chunk_size=500):
        changes = mask_changes(log.model, log.changes)
        object_repr = mask_object_repr(log.model, None, log.object_repr)
        if changes != log.changes or object_repr != log.object_repr:
            log.changes, log.object_repr = changes, object_repr
            changed.append(log)
    if changed:
        AuditLog.objects.using(alias).bulk_update(changed, ["changes", "object_repr"], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]
    operations = [migrations.RunPython(mask_past_rows, migrations.RunPython.noop)]
