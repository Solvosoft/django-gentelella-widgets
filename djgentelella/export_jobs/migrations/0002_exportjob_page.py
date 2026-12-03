from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('gtexportjobs', '0001_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='exportjob',
            name='page',
            field=models.CharField(blank=True, max_length=2000),
        ),
    ]
