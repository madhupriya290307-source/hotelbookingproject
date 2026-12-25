from django.db import migrations


def normalize_and_link_transport(apps, schema_editor):
    TransportBooking = apps.get_model("booking", "TransportBooking")
    User = apps.get_model("auth", "User")

    status_map = {
        "pending": "Pending",
        "confirmed": "Confirmed",
        "rejected": "Rejected",
        "completed": "Completed",
        "cancelled": "Cancelled",
    }

    for tb in TransportBooking.objects.all():
        updated_fields = []
        mapped = status_map.get((tb.status or "").strip().lower())
        if mapped and tb.status != mapped:
            tb.status = mapped
            updated_fields.append("status")

        if tb.user_id is None and tb.email:
            matches = list(
                User.objects.filter(
                    email__iexact=tb.email.strip(),
                    is_staff=False,
                    is_superuser=False,
                )[:2]
            )
            if len(matches) == 1:
                tb.user_id = matches[0].id
                updated_fields.append("user_id")

        if updated_fields:
            tb.save(update_fields=updated_fields)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("booking", "0010_alter_transportbooking_options_and_more"),
    ]

    operations = [
        migrations.RunPython(normalize_and_link_transport, noop_reverse),
    ]
