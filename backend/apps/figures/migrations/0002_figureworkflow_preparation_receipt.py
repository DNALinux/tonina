from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('figures', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='figureworkflow',
            name='preparation_receipt',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
