"""fal.ai implementation of the GenerationProvider Protocol.

Critical fix vs. the original implementation: `fal_client.submit()` is a
*synchronous, blocking* network call. The original code called it directly
inside an `async def` route handler, which blocks the entire event loop —
under load that stalls every other request on the process, not just the
one doing the fal call. Every submit_* method here runs the blocking SDK
call in a worker thread via `asyncio.to_thread`. Submission is deliberately
single-attempt: a timeout or server error may follow provider acceptance, so
the caller must preserve the reservation and reconcile instead of replaying.
"""
import asyncio
from typing import Any

import fal_client
import fal_client.client as fal_sdk_client
import httpx

from app.core.config import settings
from app.core.exceptions import ProviderOutcomeUnknownError
from app.services.providers.base import ProviderSubmission

# The SDK retries POST requests internally. A timeout or 5xx can happen after
# Fal accepted the job, so a transparent replay could create billable duplicates.
fal_sdk_client.MAX_ATTEMPTS = 1


class FalProvider:
    name = "fal"

    def __init__(self) -> None:
        if not settings.fal_key:
            raise RuntimeError(
                "FAL_KEY is not configured. If you're testing locally without spending fal.ai "
                "credits, set GENERATION_PROVIDER=fake instead of trying to run the real provider."
            )

    async def _submit(self, provider_model_id: str, arguments: dict[str, Any]) -> ProviderSubmission:
        try:
            handler = await asyncio.to_thread(
                fal_client.submit, provider_model_id, arguments=arguments, webhook_url=settings.fal_webhook_url
            )
        except httpx.ConnectError:
            # No connection was established, so the caller may apply its
            # bounded transient retry policy without risking duplicate work.
            raise
        except fal_sdk_client.FalClientHTTPError as exc:
            if 400 <= exc.status_code < 500 and exc.status_code != 408:
                raise
            raise ProviderOutcomeUnknownError(
                "Fal did not confirm whether the generation was accepted",
                request_id=getattr(exc, "request_id", None),
            ) from exc
        except Exception as exc:  # Unknown SDK failures may follow acceptance.
            raise ProviderOutcomeUnknownError(
                "Fal did not confirm whether the generation was accepted",
                request_id=getattr(exc, "request_id", None),
            ) from exc
        return ProviderSubmission(provider_request_id=handler.request_id, raw={"model": provider_model_id})

    async def cancel(self, provider_model_id: str, request_id: str) -> None:
        """Ask Fal to cancel; only its later callback can settle the credits."""
        await asyncio.to_thread(fal_client.cancel, provider_model_id, request_id)

    async def submit_text_to_image(self, provider_model_id: str, prompt: str, **kwargs: Any) -> ProviderSubmission:
        return await self._submit(provider_model_id, {"prompt": prompt, **kwargs})

    async def submit_image_to_image(self, provider_model_id: str, prompt: str, image_url: str, **kwargs: Any) -> ProviderSubmission:
        payload = {"prompt": prompt, **kwargs}
        if "image_urls" not in payload:
            payload["image_url"] = image_url
        return await self._submit(provider_model_id, payload)

    async def submit_text_to_video(self, provider_model_id: str, prompt: str, **kwargs: Any) -> ProviderSubmission:
        return await self._submit(provider_model_id, {"prompt": prompt, **kwargs})

    async def submit_image_to_video(self, provider_model_id: str, prompt: str, image_url: str, **kwargs: Any) -> ProviderSubmission:
        payload = {"prompt": prompt, **kwargs}
        if "image_urls" not in payload:
            payload["image_url"] = image_url
        return await self._submit(provider_model_id, payload)

    async def submit_avatar(self, provider_model_id: str, image_url: str, audio_url: str, **kwargs: Any) -> ProviderSubmission:
        return await self._submit(provider_model_id, {"image_url": image_url, "audio_url": audio_url, **kwargs})

    async def submit_video_translation(self, provider_model_id: str, video_url: str, target_language: str, **kwargs: Any) -> ProviderSubmission:
        return await self._submit(provider_model_id, {"video_url": video_url, "target_language": target_language, **kwargs})

    async def submit_audio_replace(self, provider_model_id: str, video_url: str, audio_url: str, **kwargs: Any) -> ProviderSubmission:
        return await self._submit(provider_model_id, {"video_url": video_url, "audio_url": audio_url, **kwargs})
