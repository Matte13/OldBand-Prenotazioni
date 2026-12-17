from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("agenda", "0002_servicemode")]

    operations = [
        migrations.AddField(
            model_name="booking",
            name="seen_at",
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
    ]
