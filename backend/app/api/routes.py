import asyncio
import re
import threading
import unicodedata
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app import tickets
from app.api.auth import (
    reject_locked_out,
    reject_locked_out_link,
    require_token,
    require_token_or_ticket,
)
from app.config import settings
from app.jobs.manager import FINISHED, Job, JobManager, JobStatus, QueueFullError
from app.providers import Providers, UnsupportedUrlError
from app.providers.base import DownloadOption, MediaInfo, Provider, ProviderError
from app.ratelimit import RateLimited
from app.urls import extract_url
from app.zipstream import stream_zip

router = APIRouter(prefix="/api", dependencies=[Depends(reject_locked_out), Depends(require_token)])
# Links that can't send headers: the Bearer token or a ticket for that job.
# Every route mounted here MUST have a `{job_id}` path parameter: require_token_or_ticket
# declares it, so a route without it would answer 422 instead of authenticating.
link_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(reject_locked_out_link), Depends(require_token_or_ticket)],
)

SSE_POLL_SECONDS = 0.5
RESOLVE_WAIT_SECONDS = 30

# Each resolve runs a full yt-dlp extraction in the threadpool; bound how many run at once.
_resolve_slots = threading.BoundedSemaphore(settings.max_concurrent_resolves)


def get_providers(request: Request) -> Providers:
    return request.app.state.providers


def get_jobs(request: Request) -> JobManager:
    return request.app.state.jobs


ProvidersDep = Annotated[Providers, Depends(get_providers)]
JobsDep = Annotated[JobManager, Depends(get_jobs)]


class ResolveRequest(BaseModel):
    # May be shared text that contains a link, not just the link itself.
    url: str = Field(max_length=4000)


class JobRequest(ResolveRequest):
    option: DownloadOption


def _provider_for(providers: Providers, text: str) -> tuple[Provider, str]:
    url = extract_url(text)
    if url is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No link found")
    try:
        return providers.for_url(url), url
    except UnsupportedUrlError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This site isn't supported") from None


def _content_disposition(name: str) -> str:
    """Both forms: plain `filename` for clients that ignore the UTF-8 `filename*`."""
    fallback = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    fallback = re.sub(r'[\x00-\x1f\x7f"\\]', "", fallback) or "download"
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quote(name)}"


def _job_or_404(jobs: JobManager, job_id: str) -> Job:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.post("/resolve")
def resolve(body: ResolveRequest, providers: ProvidersDep, _: RateLimited) -> MediaInfo:
    provider, url = _provider_for(providers, body.url)
    if not _resolve_slots.acquire(timeout=RESOLVE_WAIT_SECONDS):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Server is busy, try again")
    try:
        return provider.resolve(url)
    except ProviderError as e:
        detail = {"message": str(e), "code": e.code} if e.code else str(e)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail) from e
    finally:
        _resolve_slots.release()


@router.post("/jobs", status_code=status.HTTP_201_CREATED)
def create_job(body: JobRequest, providers: ProvidersDep, jobs: JobsDep, _: RateLimited) -> Job:
    provider, url = _provider_for(providers, body.url)
    if body.option not in provider.options:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "This download option isn't available for this link",
        )
    try:
        return jobs.submit(provider, url, body.option)
    except QueueFullError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Too many downloads in progress, try again later"
        ) from None


@router.get("/jobs/{job_id}")
def get_job(job_id: str, jobs: JobsDep) -> Job:
    return _job_or_404(jobs, job_id)


@link_router.get("/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request, jobs: JobsDep) -> StreamingResponse:
    """Server-sent events with the job state whenever it changes, until it finishes."""
    _job_or_404(jobs, job_id)

    async def stream() -> AsyncIterator[str]:
        last = None
        while not await request.is_disconnected():
            job = jobs.get(job_id)
            if job is None:
                return
            data = job.model_dump_json()
            if data != last:
                yield f"data: {data}\n\n"
                last = data
            if job.status in FINISHED:
                return
            await asyncio.sleep(SSE_POLL_SECONDS)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _finished_job(jobs: JobManager, job_id: str) -> Job:
    job = _job_or_404(jobs, job_id)
    if job.status is not JobStatus.DONE or not job.files:
        raise HTTPException(status.HTTP_409_CONFLICT, "Download isn't finished")
    return job


def _file_response(jobs: JobManager, job_id: str, index: int) -> FileResponse:
    job = _finished_job(jobs, job_id)
    path = jobs.file_path(job, index)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    return FileResponse(
        path, headers={"Content-Disposition": _content_disposition(job.files[index])}
    )


@link_router.get("/jobs/{job_id}/files/{index}")
def job_file_at(job_id: str, index: int, jobs: JobsDep) -> FileResponse:
    return _file_response(jobs, job_id, index)


@link_router.get("/jobs/{job_id}/file")
def job_file(job_id: str, jobs: JobsDep) -> FileResponse:
    return _file_response(jobs, job_id, 0)


@link_router.get("/jobs/{job_id}/zip")
def job_zip(job_id: str, jobs: JobsDep) -> StreamingResponse:
    job = _finished_job(jobs, job_id)
    paths = [jobs.file_path(job, i) for i in range(len(job.files))]
    if any(p is None for p in paths):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    name = f"OpenTakez-{job.platform}-{job.id[:8]}.zip"
    return StreamingResponse(
        stream_zip([p for p in paths if p is not None]),
        media_type="application/zip",
        headers={"Content-Disposition": _content_disposition(name)},
    )


class TicketResponse(BaseModel):
    ticket: str
    expires_at: datetime


@router.post("/jobs/{job_id}/ticket")
def create_ticket(job_id: str, jobs: JobsDep, _: RateLimited) -> TicketResponse:
    _job_or_404(jobs, job_id)
    ticket, expires_at = tickets.issue(job_id)
    return TicketResponse(ticket=ticket, expires_at=expires_at)


@router.delete(
    "/jobs/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={status.HTTP_202_ACCEPTED: {"model": Job, "description": "Cancelling the job"}},
)
def delete_job(job_id: str, jobs: JobsDep) -> Response:
    """Delete a finished job and its files, or ask a queued or running one to stop (202).

    A stopped job ends as an error with the code "cancelled"; delete it again to remove it.
    """
    _job_or_404(jobs, job_id)
    if not jobs.delete(job_id):
        cancelling = jobs.cancel(job_id)
        if cancelling is not None:
            return JSONResponse(
                cancelling.model_dump(mode="json"), status_code=status.HTTP_202_ACCEPTED
            )
        jobs.delete(job_id)  # It finished between the two calls.
    return Response(status_code=status.HTTP_204_NO_CONTENT)
