from celery import shared_task

from djgentelella.export_jobs import jobs


@shared_task(ignore_result=True)
def run_export_job(pk):
    """Run a job, as a Celery task."""
    jobs.run(pk)


@shared_task(ignore_result=True)
def clean_export_jobs():
    """For the beat: the jobs that stopped, and those past their time."""
    jobs.give_up_stale()
    jobs.delete_expired()
    jobs.delete_orphans()
