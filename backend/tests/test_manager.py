import threading
import time
from pathlib import Path

import pytest

from app.config import settings
from app.jobs.manager import Job, JobManager, JobStatus
from app.providers.base import (
    VIDEO_OPTIONS,
    Cancelled,
    DownloadedFiles,
    DownloadOption,
    ProviderError,
)


class ScriptedProvider:
    platform = "fake"
    options = VIDEO_OPTIONS

    def __init__(self, action=None):
        self.action = action
        # The flag the manager handed to the download, for actions that want to react to it.
        self.cancel: threading.Event | None = None

    def download(self, url, option, out_dir: Path, on_progress, cancel=None):
        self.cancel = cancel
        return self.action(out_dir)


@pytest.fixture
def manager(tmp_path):
    m = JobManager(tmp_path, max_workers=1)
    yield m
    m.shutdown()


def run(manager: JobManager, action) -> tuple[Job, Path]:
    job = manager.submit(
        ScriptedProvider(action), "https://example.com/x", DownloadOption.VIDEO_BEST
    )
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        current = manager.get(job.id)
        if current and current.status in (JobStatus.DONE, JobStatus.ERROR):
            return current, manager._job_dir(job.id)
        time.sleep(0.01)
    raise AssertionError(f"job stayed {manager.get(job.id).status}")


def test_skipped_count_is_kept(manager):
    def action(out: Path):
        (out / "a.mp4").write_bytes(b"x")
        return DownloadedFiles([out / "a.mp4"], skipped=3)

    job, _ = run(manager, action)

    assert (job.status, job.files, job.skipped) == (JobStatus.DONE, ["a.mp4"], 3)


def test_plain_file_lists_have_no_skipped(manager):
    def action(out: Path):
        (out / "a.mp4").write_bytes(b"x")
        return [out / "a.mp4"]

    job, _ = run(manager, action)

    assert job.status is JobStatus.DONE and job.skipped == 0


def test_unreadable_result_ends_in_error_and_cleans_up(manager):
    def action(out: Path):
        return [out / "never-written.mp4"]  # stat() raises

    job, job_dir = run(manager, action)

    assert job.status is JobStatus.ERROR and job.error
    assert not job_dir.exists()


def test_failure_to_create_the_job_directory_is_an_error(manager, monkeypatch):
    def broken_mkdir(self, *a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "mkdir", broken_mkdir)

    job, _ = run(manager, lambda out: [])

    assert job.status is JobStatus.ERROR


@pytest.mark.parametrize("error", [ProviderError("nope"), RuntimeError("boom")])
def test_failed_downloads_remove_partial_files(manager, error):
    def action(out: Path):
        (out / "half.mp4.part").write_bytes(b"x")
        raise error

    job, job_dir = run(manager, action)

    assert job.status is JobStatus.ERROR
    assert not job_dir.exists()


def test_job_over_the_size_limit_is_an_error_without_files(manager, monkeypatch):
    monkeypatch.setattr(settings, "max_job_mb", 0)

    def action(out: Path):
        (out / "a.mp4").write_bytes(b"x")
        return [out / "a.mp4"]

    job, job_dir = run(manager, action)

    assert job.status is JobStatus.ERROR and "larger than the limit" in (job.error or "")
    assert not job_dir.exists()


# --- cancelling ---


def wait_until(predicate, timeout: float = 5) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition never became true")
        time.sleep(0.01)


def ended(manager: JobManager, job_id: str) -> Job:
    wait_until(lambda: manager.get(job_id).status in (JobStatus.DONE, JobStatus.ERROR))
    return manager.get(job_id)


def submit(manager: JobManager, provider: ScriptedProvider) -> Job:
    return manager.submit(provider, "https://example.com/x", DownloadOption.VIDEO_BEST)


def is_running(manager: JobManager, job: Job) -> bool:
    return manager.get(job.id).status is JobStatus.RUNNING


def holding_until_cancelled() -> ScriptedProvider:
    """A download that cooperates: it runs until the manager asks it to stop."""
    provider = ScriptedProvider()

    def action(out: Path):
        (out / "half.mp4.part").write_bytes(b"x")
        assert provider.cancel.wait(5), "never asked to stop"
        raise Cancelled

    provider.action = action
    return provider


def holding_until(release: threading.Event) -> ScriptedProvider:
    """A download that ignores cancel requests and finishes once it is released."""

    def action(out: Path):
        release.wait(5)
        (out / "a.mp4").write_bytes(b"x")
        return [out / "a.mp4"]

    return ScriptedProvider(action)


def test_cancelling_a_running_job_stops_it_and_removes_its_files(manager):
    job = submit(manager, holding_until_cancelled())
    wait_until(lambda: (manager._job_dir(job.id) / "half.mp4.part").exists())

    assert manager.cancel(job.id) is not None
    final = ended(manager, job.id)

    assert (final.status, final.error_code) == (JobStatus.ERROR, "cancelled")
    assert not manager._job_dir(job.id).exists()


def test_cancelling_a_queued_job_ends_it_without_running_it(manager):
    release = threading.Event()
    first = submit(manager, holding_until(release))
    wait_until(lambda: is_running(manager, first))
    ran = []
    second = submit(manager, ScriptedProvider(lambda out: ran.append(out) or []))

    cancelled = manager.cancel(second.id)

    assert cancelled is not None
    assert (cancelled.status, cancelled.error_code) == (JobStatus.ERROR, "cancelled")
    release.set()
    assert ended(manager, first.id).status is JobStatus.DONE
    assert not ran
    assert not manager._job_dir(second.id).exists()


def test_cancel_wins_over_a_download_that_finishes_anyway(manager):
    release = threading.Event()
    job = submit(manager, holding_until(release))
    wait_until(lambda: is_running(manager, job))

    assert manager.cancel(job.id) is not None
    release.set()
    final = ended(manager, job.id)

    assert (final.status, final.error_code, final.files) == (JobStatus.ERROR, "cancelled", [])
    assert not manager._job_dir(job.id).exists()


def test_cancelling_frees_the_slot_for_the_next_job(manager):
    first = submit(manager, holding_until_cancelled())
    wait_until(lambda: is_running(manager, first))
    second = submit(manager, ScriptedProvider(lambda out: []))

    manager.cancel(first.id)

    assert ended(manager, second.id).status is JobStatus.DONE


def test_cancelling_twice_is_fine_until_the_job_has_ended(manager):
    release = threading.Event()
    job = submit(manager, holding_until(release))
    wait_until(lambda: is_running(manager, job))

    assert manager.cancel(job.id) is not None
    assert manager.cancel(job.id) is not None
    release.set()
    ended(manager, job.id)

    assert manager.cancel(job.id) is None


def test_cancel_has_nothing_to_do_for_finished_or_unknown_jobs(manager):
    job, _ = run(manager, lambda out: [])

    assert manager.cancel(job.id) is None
    assert manager.cancel("unknown") is None
    assert manager.get(job.id).status is JobStatus.DONE


def test_a_failure_after_a_cancel_still_ends_as_cancelled(manager):
    provider = ScriptedProvider()

    def action(out: Path):
        assert provider.cancel.wait(5)
        raise RuntimeError("the connection was torn down")

    provider.action = action
    job = submit(manager, provider)
    wait_until(lambda: is_running(manager, job))

    manager.cancel(job.id)

    assert ended(manager, job.id).error_code == "cancelled"


def test_shutdown_stops_running_downloads(tmp_path):
    manager = JobManager(tmp_path, max_workers=1)
    job = submit(manager, holding_until_cancelled())
    wait_until(lambda: is_running(manager, job))

    manager.shutdown()

    assert ended(manager, job.id).error_code == "cancelled"
