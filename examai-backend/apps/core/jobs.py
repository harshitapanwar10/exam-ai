"""Start a Celery task so it works with AND without Redis/worker (Render Free).

* A real queue is configured and reachable        -> the task goes to the worker.
* No queue (CELERY_TASK_ALWAYS_EAGER) or unreachable -> the task runs inside this server; with
  PROCESS_IN_BACKGROUND_THREAD it runs in a background thread so the web request returns at once.
"""
import logging
import threading

from django.conf import settings

log = logging.getLogger(__name__)


def _close_thread_connections():
    from django.db import connections
    connections.close_all()


def _run_here(task, args, on_error):
    try:
        task.apply(args=list(args))
    except Exception:
        log.exception("task %s failed to run locally", getattr(task, "name", task))
        if on_error:
            try:
                on_error()
            except Exception:
                log.exception("on_error handler failed")


def _run_here_maybe_in_background(task, args, on_error):
    if not settings.PROCESS_IN_BACKGROUND_THREAD:
        return _run_here(task, args, on_error)

    def job():
        try:
            _run_here(task, args, on_error)
        finally:
            _close_thread_connections()
    threading.Thread(target=job, name=f"job-{getattr(task, 'name', 'task')}", daemon=True).start()


def dispatch(task, *args, on_error=None):
    if settings.CELERY_TASK_ALWAYS_EAGER:
        return _run_here_maybe_in_background(task, args, on_error)
    try:
        return task.delay(*args)
    except Exception:
        log.exception("queue unreachable for %s - running it in this server instead", getattr(task, "name", task))
    return _run_here_maybe_in_background(task, args, on_error)
