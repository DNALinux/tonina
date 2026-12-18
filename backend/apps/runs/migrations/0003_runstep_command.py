from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('runs', '0002_analysisplan_conversation'),
    ]

    operations = [
        migrations.AddField(
            model_name='runstep',
            name='command',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
