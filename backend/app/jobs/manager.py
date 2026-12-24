import logging
import shutil
import threading
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import settings
from app.providers.base import Cancelled, DownloadOption, Progress, Provider, ProviderError

log = logging.getLogger(__name__)


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"


FINISHED = {JobStatus.DONE, JobStatus.ERROR}


class Job(BaseModel):
    id: str
    url: str
    platform: str
    option: DownloadOption
    status: JobStatus = JobStatus.QUEUED
    progress: Progress | None = None
    # Unique basenames in download order, with the size in bytes of each.
    files: list[str] = []
    sizes: list[int] = []
    # Playlist entries or carousel items that failed while the others succeeded.
    skipped: int = 0
    error: str | None = None
    error_code: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class QueueFullError(Exception):
    pass


class JobManager:
    """Runs downloads in a thread pool. Jobs live in memory; each has its own directory.

    Jobs are short-lived (files are deleted after a TTL), so nothing survives a restart.
    """

    def __init__(self, data_dir: Path, max_workers: int, max_queued: int = 20):
        self._root = data_dir / "jobs"
        # Directories left over from a previous run have no job record anymore.
        shutil.rmtree(self._root, ignore_errors=True)
        self._root.mkdir(parents=True)
        self._jobs: dict[str, Job] = {}
        # Re-entrant: the end of a job is decided under the lock and written through `_update`.
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="download")
        self._max_queued = max_queued
        # Unfinished jobs only: the flag that asks a download to stop, and its place in the pool.
        self._stops: dict[str, threading.Event] = {}
        self._futures: dict[str, Future[None]] = {}

    def submit(self, provider: Provider, url: str, option: DownloadOption) -> Job:
        job = Job(id=uuid.uuid4().hex, url=url, platform=provider.platform, option=option)
        stop = threading.Event()
        with self._lock:
            pending = sum(j.status not in FINISHED for j in self._jobs.values())
            if pending >= self._max_queued:
                raise QueueFullError
            self._jobs[job.id] = job
            self._stops[job.id] = stop
            # Under the lock, so the worker can't end the job before its future is recorded.
            self._futures[job.id] = self._pool.submit(self._run, job.id, provider, stop)
        return job.model_copy()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.model_copy(deep=True) if job else None

    def file_path(self, job: Job, index: int) -> Path | None:
        """The result file at `index`, or None if there is no such regular file inside the job."""
        if not 0 <= index < len(job.files):
            return None
        job_dir = self._job_dir(job.id)
        path = job_dir / job.files[index]
        if (
            path.is_symlink()
            or not path.is_file()
            or not path.resolve().is_relative_to(job_dir.resolve())
        ):
            return None
        return path

    def delete(self, job_id: str) -> bool:
        """Remove a finished job and its files. Unfinished jobs are left alone, see `cancel`."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status not in FINISHED:
                return False
            del self._jobs[job_id]
        shutil.rmtree(self._job_dir(job_id), ignore_errors=True)
        return True

    def cancel(self, job_id: str) -> Job | None:
        """Ask a queued or running job to stop; None if there is no such unfinished job.

        A queued job ends at once. A running one ends when its download notices the request.
        Either way it ends as an error with the code "cancelled", also if it was about to finish.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            stop = self._stops.get(job_id)
            if job is None or stop is None or job.status in FINISHED:
                return None
            stop.set()
            future = self._futures.get(job_id)
            if future is not None and future.cancel():
                # It never started, so no worker will run it or clean up after it.
                reason = Cancelled()
                self._update(
                    job_id, status=JobStatus.ERROR, error=str(reason), error_code=reason.code
                )
                del self._stops[job_id]
                del self._futures[job_id]
            return job.model_copy(deep=True)

    def cleanup(self, max_age: timedelta) -> int:
        cutoff = datetime.now(UTC) - max_age
        with self._lock:
            expired = [
                job.id
                for job in self._jobs.values()
                if job.status in FINISHED and job.created_at < cutoff
            ]
        return sum(self.delete(job_id) for job_id in expired)

    def shutdown(self) -> None:
        # A running download would otherwise keep the process alive until it is done.
        with self._lock:
            for stop in self._stops.values():
                stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _job_dir(self, job_id: str) -> Path:
        return self._root / job_id

    def _update(self, job_id: str, **changes: object) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                for key, value in changes.items():
                    setattr(job, key, value)

    def _run(self, job_id: str, provider: Provider, stop: threading.Event) -> None:
        job = self.get(job_id)
        if job is None:
            return
        out_dir = self._job_dir(job_id)
        # Whatever goes wrong, the job must end in ERROR and leave no files behind.
        try:
            out_dir.mkdir()
            self._update(job_id, status=JobStatus.RUNNING)
            if stop.is_set():
                raise Cancelled
            files = provider.download(
                job.url, job.option, out_dir, lambda p: self._update(job_id, progress=p), stop
            )
            sizes = [f.stat().st_size for f in files]
            if sum(sizes) > settings.max_job_mb * 1024 * 1024:
                raise ProviderError(
                    f"The download is larger than the limit of {settings.max_job_mb} MB."
                )
        except ProviderError as e:
            self._fail(job_id, out_dir, stop, e)
        except Exception:
            if not stop.is_set():
                log.exception("Download %s failed", job_id)
            self._fail(job_id, out_dir, stop, ProviderError("Unexpected error while downloading"))
        else:
            skipped = getattr(files, "skipped", 0)
            if skipped:
                log.warning("Download %s: %d item(s) failed, the rest was kept", job_id, skipped)
            self._complete(
                job_id,
                out_dir,
                stop,
                files=[f.name for f in files],
                sizes=sizes,
                skipped=skipped,
            )
        finally:
            with self._lock:
                self._stops.pop(job_id, None)
                self._futures.pop(job_id, None)

    def _fail(
        self, job_id: str, out_dir: Path, stop: threading.Event, error: ProviderError
    ) -> None:
        shutil.rmtree(out_dir, ignore_errors=True)
        with self._lock:
            # Once a cancel was asked for, that is how the job ends, whatever else went wrong.
            if stop.is_set():
                error = Cancelled()
            self._update(job_id, status=JobStatus.ERROR, error=str(error), error_code=error.code)

    def _complete(
        self, job_id: str, out_dir: Path, stop: threading.Event, **changes: object
    ) -> None:
        with self._lock:
            # `cancel` takes the same lock: it either came first, or it finds the job done.
            cancelled = stop.is_set()
            if not cancelled:
                self._update(job_id, status=JobStatus.DONE, **changes)
        if cancelled:
            self._fail(job_id, out_dir, stop, Cancelled())
