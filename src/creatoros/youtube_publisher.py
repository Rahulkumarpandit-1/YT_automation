"""Phase 4: YouTube OAuth 2.0 authentication, resumable upload, and Shorts thumbnail application."""

from __future__ import annotations

import gc
import http.server
import json
import shutil
import socket
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

# Prefer IPv4 on Windows networks where IPv6 routes time out with WinError 10060
_ORIG_GETADDRINFO = socket.getaddrinfo


def _ipv4_first_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    res = _ORIG_GETADDRINFO(host, port, family, type, proto, flags)
    v4 = [r for r in res if r[0] == socket.AF_INET]
    return v4 if v4 else res


socket.getaddrinfo = _ipv4_first_getaddrinfo

from creatoros.config import Settings
from creatoros.db import JobStore, PublishStore
from creatoros.models import AspectRatio, JobStatus, PublishedVideoRecord, PublishStatus, VideoScript

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]

_PENDING_OAUTH_LOCK = threading.Lock()
_PENDING_OAUTH_SERVER: http.server.HTTPServer | None = None
_PENDING_OAUTH_STOP: threading.Event | None = None


def stop_pending_oauth_flow() -> None:
    global _PENDING_OAUTH_SERVER, _PENDING_OAUTH_STOP
    with _PENDING_OAUTH_LOCK:
        if _PENDING_OAUTH_STOP is not None:
            _PENDING_OAUTH_STOP.set()
            _PENDING_OAUTH_STOP = None
        if _PENDING_OAUTH_SERVER is not None:
            try:
                _PENDING_OAUTH_SERVER.server_close()
            except Exception:
                pass
            _PENDING_OAUTH_SERVER = None


def load_youtube_credentials(settings: Settings, *, interactive: bool = False):
    """Load, refresh, or interactively acquire YouTube OAuth 2.0 user credentials."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    token_path = settings.youtube_token_file
    creds = None
    if token_path.exists():
        try:
            raw_tok = token_path.read_text(encoding="utf-8").strip()
            if not raw_tok:
                raise ValueError("empty token file")
            creds = Credentials.from_authorized_user_info(json.loads(raw_tok), YOUTUBE_SCOPES)
        except (ValueError, json.JSONDecodeError):
            try:
                token_path.unlink(missing_ok=True)
            except Exception:
                pass
            creds = None
            if not interactive:
                raise RuntimeError(
                    "YouTube OAuth token file was empty or corrupted and has been cleared. "
                    "Open 'Publish & Automation' and click 'Connect YouTube Channel' to sign in again."
                )

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            token_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_tok = token_path.with_suffix(token_path.suffix + ".tmp")
            tmp_tok.write_text(creds.to_json(), encoding="utf-8")
            tmp_tok.replace(token_path)
            return creds
        except Exception as exc:
            err_l = str(exc).lower()
            if any(k in err_l for k in ("invalid_grant", "expired", "revoked", "token")):
                # Clear dead cached refresh token so Studio does not stay falsely "Connected"
                try:
                    token_path.unlink(missing_ok=True)
                except Exception:
                    pass
                creds = None
                if not interactive:
                    raise RuntimeError(
                        "YouTube OAuth session expired or was revoked (invalid_grant). "
                        "Open 'Publish & Automation' and click 'Connect YouTube Channel' to sign in again."
                    ) from exc
            else:
                raise

    if not interactive:
        if _find_valid_secrets_file(settings) is not None:
            raise RuntimeError(
                "YouTube channel not signed in yet. Open 'Publish & Automation' -> click 'Connect YouTube Channel' to sign in with Google."
            )
        raise RuntimeError(
            "YouTube OAuth not configured yet. Open 'Publish & Automation', paste/upload your Google Desktop OAuth JSON, and connect your channel."
        )

    secrets_path = _find_valid_secrets_file(settings)
    if secrets_path is None:
        raise FileNotFoundError(
            f"Missing or incomplete OAuth client secrets file: {settings.youtube_client_secrets_file}. "
            "Download a Desktop App OAuth 2.0 Client JSON from Google Cloud Console "
            "and paste/upload it in Publish & Automation (or save to .cache/youtube_client_secret.json)."
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), YOUTUBE_SCOPES)
    creds = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def _normalize_client_secrets(parsed: Any) -> dict[str, Any]:
    """Validate and normalize a Google OAuth 2.0 client secrets payload."""
    if not isinstance(parsed, dict):
        raise ValueError("Invalid OAuth JSON: root must be a JSON object.")
    key = "installed" if isinstance(parsed.get("installed"), dict) else ("web" if isinstance(parsed.get("web"), dict) else "")
    if not key:
        raise ValueError("Invalid OAuth JSON: expected 'installed' (Desktop App) or 'web' client configuration.")
    cfg = dict(parsed[key])
    cid = str(cfg.get("client_id") or "").strip()
    csec = str(cfg.get("client_secret") or "").strip()
    if len(cid) < 8 or len(csec) < 6:
        raise ValueError("Invalid OAuth JSON: client_id or client_secret looks incomplete.")
    cfg.setdefault("auth_uri", "https://accounts.google.com/o/oauth2/auth")
    cfg.setdefault("token_uri", "https://oauth2.googleapis.com/token")
    cfg.setdefault("redirect_uris", ["http://localhost"])
    return {key: cfg}


def _find_valid_secrets_file(settings: Settings) -> Path | None:
    import json

    candidates = [settings.youtube_client_secrets_file] + sorted(settings.cache_dir.glob("client_secret*.json"))
    for cand in candidates:
        if not cand.exists() or not cand.is_file():
            continue
        try:
            _normalize_client_secrets(json.loads(cand.read_text(encoding="utf-8")))
            return cand
        except Exception:
            continue
    return None


def oauth_status(settings: Settings) -> dict[str, bool]:
    """Return non-secret OAuth setup readiness flags."""
    has_secrets = _find_valid_secrets_file(settings) is not None
    return {
        "client_secrets_present": has_secrets,
        "token_present": settings.youtube_token_file.exists(),
    }


def start_web_oauth_flow(settings: Settings, *, open_browser: bool = False) -> dict[str, Any]:
    """Start non-blocking localhost OAuth flow and return Google consent `auth_url` immediately."""
    global _PENDING_OAUTH_SERVER, _PENDING_OAUTH_STOP
    try:
        load_youtube_credentials(settings, interactive=False)
        return {"authorized": True, "auth_url": None}
    except Exception:
        pass

    secrets_path = _find_valid_secrets_file(settings)
    if secrets_path is None:
        raise FileNotFoundError(
            f"Missing or incomplete OAuth client secrets file: {settings.youtube_client_secrets_file}. "
            "Paste or upload a valid Desktop App OAuth JSON first."
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    stop_pending_oauth_flow()

    with _PENDING_OAUTH_LOCK:
        done_flag = threading.Event()
        token_path = settings.youtube_token_file
        flow_holder: dict[str, Any] = {}

        class _CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                code = (params.get("code") or [None])[0]
                err = (params.get("error") or [None])[0]
                if code:
                    try:
                        flow_holder["flow"].fetch_token(code=code)
                        creds = flow_holder["flow"].credentials
                        token_path.parent.mkdir(parents=True, exist_ok=True)
                        token_path.write_text(creds.to_json(), encoding="utf-8")
                        body = (
                            "<html><body style='font-family:sans-serif;background:#070a12;color:#f3f6fc;text-align:center;padding:48px;'>"
                            "<h2 style='color:#10b981;'>YouTube Channel Connected!</h2>"
                            "<p>Your OAuth token is saved in CreatorOS. You can close this tab and return to CreatorOS Studio.</p>"
                            "<script>setTimeout(()=>window.close(),1500);</script></body></html>"
                        )
                        self.send_response(200)
                    except Exception as exc:
                        body = f"<html><body><h2>OAuth Token Exchange Failed</h2><pre>{exc}</pre></body></html>"
                        self.send_response(500)
                    done_flag.set()
                elif err:
                    body = f"<html><body><h2>Google OAuth Cancelled / Denied</h2><p>{err}</p></body></html>"
                    self.send_response(400)
                    done_flag.set()
                else:
                    body = "<html><body>Waiting for Google OAuth code...</body></html>"
                    self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body.encode("utf-8"))

            def log_message(self, format: str, *args: object) -> None:
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        server.timeout = 0.5
        port = server.server_address[1]
        flow = InstalledAppFlow.from_client_secrets_file(
            str(secrets_path),
            YOUTUBE_SCOPES,
            redirect_uri=f"http://localhost:{port}/",
        )
        flow_holder["flow"] = flow
        auth_url, _ = flow.authorization_url(access_type="offline", prompt="consent")
        _PENDING_OAUTH_SERVER = server
        _PENDING_OAUTH_STOP = done_flag

        def _serve() -> None:
            deadline = time.time() + 300.0
            try:
                while not done_flag.is_set() and time.time() < deadline:
                    try:
                        server.handle_request()
                    except (OSError, ValueError):
                        break
            finally:
                try:
                    server.server_close()
                except Exception:
                    pass

        threading.Thread(target=_serve, name="creatoros-oauth-callback", daemon=True).start()

    if open_browser:
        import webbrowser

        webbrowser.open(auth_url)

    return {"authorized": False, "auth_url": auth_url, "redirect_port": port}


def save_client_secrets_json(settings: Settings, raw_json: str) -> Path:
    """Validate and save Google OAuth 2.0 client secret JSON into `.cache`."""
    import json

    normalized = _normalize_client_secrets(json.loads(raw_json))
    dest = settings.youtube_client_secrets_file
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(normalized, indent=2), encoding="utf-8")
    return dest


def disconnect_youtube(settings: Settings) -> bool:
    """Remove stored OAuth token so user can reconnect or switch channels."""
    if settings.youtube_token_file.exists():
        settings.youtube_token_file.unlink()
        return True
    return False


def get_connected_channel_info(settings: Settings, youtube_service: Any | None = None) -> dict[str, Any] | None:
    """Fetch connected YouTube channel metadata (title, handle, stats) when OAuth is ready."""
    if youtube_service is None and not settings.youtube_token_file.exists():
        return None
    try:
        if youtube_service is None:
            from googleapiclient.discovery import build

            creds = load_youtube_credentials(settings, interactive=False)
            youtube_service = build("youtube", "v3", credentials=creds)
        resp = youtube_service.channels().list(part="snippet,statistics", mine=True).execute()
        items = resp.get("items") or []
        if not items:
            return None
        ch = items[0]
        snip = ch.get("snippet", {})
        stats = ch.get("statistics", {})
        thumbs = snip.get("thumbnails", {})
        avatar = (thumbs.get("default") or thumbs.get("medium") or {}).get("url", "")
        return {
            "channel_id": ch.get("id", ""),
            "title": snip.get("title", "Connected Channel"),
            "custom_url": snip.get("customUrl", ""),
            "avatar_url": avatar,
            "subscriber_count": int(stats.get("subscriberCount", 0) or 0),
            "video_count": int(stats.get("videoCount", 0) or 0),
            "view_count": int(stats.get("viewCount", 0) or 0),
        }
    except Exception:
        return None


def sanitize_youtube_text(text: str, max_len: int = 5000) -> str:
    """Strip characters rejected by YouTube Data API v3 ('<' / '>' / control chars)."""
    s = str(text or "")
    s = s.replace("->", "→").replace("<-", "←")
    s = s.replace("<", "").replace(">", "")
    s = "".join(ch for ch in s if ch in "\n\r\t" or ord(ch) >= 32)
    return s.strip()[:max_len]


def build_rich_youtube_description(
    script: VideoScript,
    job: Any,
    *,
    meta: dict[str, Any] | None = None,
) -> str:
    """Build a multi-section, story-grounded YouTube description with hook, summary, highlights, CTA & SEO tags."""
    meta = meta or {}
    title = (script.title_candidates[0] if script.title_candidates else job.topic).strip()
    base_desc = (script.description or "").strip()
    hook_line = (script.hook_summary or "").strip()

    # Extract readable story teaser beats (prefer English caption in Hinglish mode) without spoiling the finale
    beats = list(script.beats or [])
    teaser_lines: list[str] = []
    for idx, b in enumerate(beats[:-1] if len(beats) > 2 else beats):
        cap = (getattr(b, "caption", "") or "").strip()
        nar = (b.narration or "").strip()
        txt = cap if cap else nar
        if txt and txt.lower() not in (title.lower(), base_desc.lower()) and not txt.startswith("["):
            teaser_lines.append(txt)
        if len(teaser_lines) >= 3:
            break

    char_names = list(
        dict.fromkeys(
            c.name.strip()
            for b in beats
            for c in (getattr(b, "cast", None) or [])
            if getattr(c, "name", "") and c.name.strip().lower() not in ("narrator", "crowd")
        )
    )
    settings_used = list(
        dict.fromkeys(
            str(getattr(b, "setting", "") or "").replace("_", " ").title()
            for b in beats
            if getattr(b, "setting", "")
        )
    )

    sections: list[str] = []
    if base_desc and len(base_desc) >= 24:
        sections.append(base_desc)
    elif hook_line:
        sections.append(hook_line)
    else:
        sections.append(title)

    if hook_line and hook_line.lower() not in sections[0].lower() and len(hook_line) > 12:
        sections.append(f"Hook: {hook_line}")

    if teaser_lines:
        story_bullets = "\n".join(f"• {line}" for line in teaser_lines)
        sections.append(f"Inside This Story:\n{story_bullets}")

    details_parts: list[str] = []
    if char_names:
        details_parts.append(f"Characters: {', '.join(char_names[:4])}")
    if settings_used:
        details_parts.append(f"Scenes: {', '.join(settings_used[:3])}")
    if details_parts:
        sections.append(" | ".join(details_parts))

    cta_line = (getattr(script, "pinned_comment", "") or "").strip()
    if cta_line:
        sections.append(f"{cta_line}\nLike & Subscribe for daily animated stories!")
    else:
        sections.append(
            "What did you think of this twist? Would you react the same way? Drop your thoughts in the comments & subscribe for daily animated stories!"
        )

    clean_tags: list[str] = []
    for h in (script.hashtags or []) + ["#shorts", "#animation", "#storytime", "#3danimation"]:
        tag = h if h.startswith("#") else f"#{h}"
        if tag.lower() not in {t.lower() for t in clean_tags}:
            clean_tags.append(tag)
    sections.append(" ".join(clean_tags[:14]))

    return sanitize_youtube_text("\n\n".join(s for s in sections if s.strip()), 5000)


YOUTUBE_CATEGORIES: list[dict[str, str]] = [
    {"id": "1", "label": "Film & Animation"},
    {"id": "23", "label": "Comedy"},
    {"id": "24", "label": "Entertainment"},
    {"id": "27", "label": "Education"},
    {"id": "28", "label": "Science & Technology"},
    {"id": "22", "label": "People & Blogs"},
    {"id": "20", "label": "Gaming"},
]


def build_youtube_metadata_payload(
    script: VideoScript | None,
    job: Any,
    settings: Settings,
    *,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute complete YouTube Studio metadata dict honoring saved user overrides in `job_meta.json`."""
    meta = dict(meta or {})
    saved = dict(meta.get("youtube_metadata") or {})
    is_shorts = job.aspect_ratio == AspectRatio.SHORTS

    if script is not None:
        default_title = (script.title_candidates[0] if script.title_candidates else job.topic).strip()[:100]
        default_tags = [h.lstrip("#") for h in (script.hashtags or []) if h.strip()]
        default_desc = build_rich_youtube_description(script, job, meta=meta)
    else:
        default_title = str(job.topic or "Untitled Short").strip()[:100]
        default_tags = ["animation", "storytime", "shorts"]
        default_desc = str(job.topic or "")

    title = str(saved.get("title") or default_title).strip()[:100] or default_title
    desc = str(saved.get("description") or default_desc).strip()[:5000] or default_desc
    raw_tags = saved.get("tags")
    if isinstance(raw_tags, list) and raw_tags:
        tags = [str(t).strip().lstrip("#") for t in raw_tags if str(t).strip()][:20]
    else:
        tags = default_tags[:20]

    if is_shorts:
        if not any(t.lower() == "shorts" for t in tags):
            tags.insert(0, "shorts")
        if "#shorts" not in desc.lower():
            desc = f"{desc} #shorts".strip()[:5000]

    vis_style = str(meta.get("visual_style") or "").lower()
    story_m = str(meta.get("story_mode") or "").lower()
    lang_m = str(meta.get("language") or "en").lower()
    default_lang = str(saved.get("default_audio_language") or ("hi" if lang_m in ("hi", "hinglish") else "en")).strip() or "en"

    cat_id = str(saved.get("category_id") or "").strip()
    if not cat_id:
        cat_id = settings.youtube_category_id
        if cat_id == "28":
            if story_m == "comedy_skit":
                cat_id = "23"
            elif vis_style == "cartoon" or is_shorts:
                cat_id = "1"

    made_for_kids = bool(saved.get("made_for_kids", False))
    return {
        "title": sanitize_youtube_text(title, 100),
        "description": sanitize_youtube_text(desc, 5000),
        "tags": tags[:15],
        "category_id": cat_id,
        "made_for_kids": made_for_kids,
        "default_audio_language": default_lang,
        "title_candidates": list(script.title_candidates) if script is not None else [title],
        "category_options": YOUTUBE_CATEGORIES,
    }


class YouTubePublisher:
    """Uploads QA-passed videos via YouTube Data API v3 and applies thumbnails safely."""

    def __init__(self, settings: Settings, youtube_service: Any | None = None) -> None:
        self.settings = settings
        self.job_store = JobStore(settings.db_path)
        self.publish_store = PublishStore(settings.db_path)
        self._service = youtube_service

    def _get_service(self):
        if self._service is not None:
            return self._service
        from googleapiclient.discovery import build

        creds = load_youtube_credentials(self.settings, interactive=False)
        self._service = build("youtube", "v3", credentials=creds)
        return self._service

    def upload_job(
        self,
        job_id: str,
        *,
        privacy_status: PublishStatus = PublishStatus.PRIVATE,
        scheduled_publish_at: str | None = None,
        allow_unpassed_qa: bool = False,
        poll_interval_sec: float = 4.0,
        max_poll_attempts: int = 12,
        title_override: str | None = None,
        description_override: str | None = None,
        tags_override: list[str] | None = None,
        category_id_override: str | None = None,
        made_for_kids: bool | None = None,
        default_audio_language: str | None = None,
    ) -> PublishedVideoRecord:
        """Upload `final_video.mp4` for `job_id`, wait for processing, and set thumbnail."""
        job = self.job_store.get_job(job_id)
        if job is None:
            raise KeyError(f"Unknown job_id: {job_id}")
        if not allow_unpassed_qa and job.status != JobStatus.QA_PASSED:
            raise ValueError(f"Job {job_id} has status {job.status.value}; QA_PASSED required before upload.")

        work_dir = Path(job.work_dir)
        video_path = work_dir / "final_video.mp4"
        script_path = work_dir / "script.json"
        thumb_path = work_dir / "thumbnail.png"
        if not video_path.is_file():
            raise FileNotFoundError(f"Missing final video: {video_path}")

        meta_path = work_dir / "job_meta.json"
        meta: dict[str, Any] = {}
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta = {}

        script = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8")) if script_path.exists() else None
        yt_payload = build_youtube_metadata_payload(script, job, self.settings, meta=meta)
        title = sanitize_youtube_text(title_override if title_override and title_override.strip() else yt_payload["title"], 100)
        desc = sanitize_youtube_text(description_override if description_override and description_override.strip() else yt_payload["description"], 5000)
        tags = [str(t).strip().lstrip("#") for t in tags_override if str(t).strip()][:15] if tags_override is not None else yt_payload["tags"]
        is_shorts = job.aspect_ratio == AspectRatio.SHORTS
        if is_shorts:
            if not any(t.lower() == "shorts" for t in tags):
                tags.insert(0, "shorts")
            if "#shorts" not in desc.lower():
                desc = f"{desc} #shorts".strip()[:5000]
        cat_id = (category_id_override.strip() if category_id_override and category_id_override.strip() else yt_payload["category_id"])
        audio_lang = (default_audio_language.strip() if default_audio_language and default_audio_language.strip() else yt_payload["default_audio_language"])
        kids_flag = bool(made_for_kids) if made_for_kids is not None else bool(yt_payload["made_for_kids"])

        status_body: dict[str, Any] = {
            "privacyStatus": privacy_status.value,
            "selfDeclaredMadeForKids": kids_flag,
        }
        if scheduled_publish_at and privacy_status == PublishStatus.PRIVATE:
            status_body["publishAt"] = scheduled_publish_at

        body = {
            "snippet": {
                "title": title,
                "description": desc,
                "tags": tags[:15],
                "categoryId": cat_id,
                "defaultAudioLanguage": audio_lang,
            },
            "status": status_body,
        }

        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaFileUpload

        youtube = self._get_service()
        # Use 2 MB chunks + explicit retries for resilience against transient WinError 10060 / Wi-Fi stalls.
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", chunksize=2 * 1024 * 1024, resumable=True)
        req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

        response = None
        retries = 0
        max_retries = 6
        while response is None:
            try:
                _, response = req.next_chunk(num_retries=3)
                retries = 0
            except HttpError as exc:
                status = getattr(getattr(exc, "resp", None), "status", None)
                if status in (429, 500, 502, 503, 504) and retries < max_retries:
                    retries += 1
                    time.sleep(min(20.0, 2.0 * retries))
                    continue
                raise
            except (OSError, TimeoutError, ConnectionError) as exc:
                if retries < max_retries:
                    retries += 1
                    # Reset underlying socket/httplib connection on transient TCP drop (e.g., WinError 10060).
                    try:
                        if hasattr(req, "http") and hasattr(req.http, "connections"):
                            req.http.connections.clear()
                    except Exception:
                        pass
                    time.sleep(min(20.0, 2.0 * retries))
                    continue
                raise RuntimeError(
                    f"YouTube upload timed out after {max_retries} retries ({exc}). "
                    "Check internet stability and click Publish / Schedule again."
                ) from exc

        yt_id = response["id"]
        actual_privacy = response.get("status", {}).get("privacyStatus", privacy_status.value)

        thumb_applied = False
        if thumb_path.is_file():
            if self._wait_for_processing(
                youtube,
                yt_id,
                poll_interval_sec=poll_interval_sec,
                max_attempts=max_poll_attempts,
            ):
                try:
                    thumb_media = MediaFileUpload(str(thumb_path), mimetype="image/png")
                    youtube.thumbnails().set(videoId=yt_id, media_body=thumb_media).execute()
                    thumb_applied = True
                except Exception:
                    thumb_applied = False

        rec = PublishedVideoRecord(
            youtube_video_id=yt_id,
            job_id=job.job_id,
            title=title,
            privacy_status=PublishStatus(actual_privacy),
            thumbnail_applied=thumb_applied,
            scheduled_publish_at=scheduled_publish_at,
        )
        saved = self.publish_store.save_published_video(rec)
        try:
            del media
        except Exception:
            pass
        gc.collect()
        cleanup_job_media(job.job_id, work_dir, settings=self.settings, keep_meta=True)
        return saved

    def update_video_metadata(self, job_id: str) -> str:
        """Regenerate and push a rich SEO video description onto an already-uploaded YouTube video."""
        job = self.job_store.get_job(job_id)
        if job is None:
            raise KeyError(f"Unknown job_id: {job_id}")
        pub = self.publish_store.get_by_job(job_id)
        if pub is None:
            raise ValueError(f"Job {job_id} has not been uploaded to YouTube yet.")
        work_dir = Path(job.work_dir)
        script_path = work_dir / "script.json"
        if not script_path.exists():
            raise FileNotFoundError(f"Missing script.json for {job_id}")
        meta: dict[str, Any] = {}
        if (work_dir / "job_meta.json").exists():
            try:
                meta = json.loads((work_dir / "job_meta.json").read_text(encoding="utf-8"))
            except Exception:
                meta = {}
        script = VideoScript.model_validate_json(script_path.read_text(encoding="utf-8"))
        rich_desc = build_rich_youtube_description(script, job, meta=meta)
        youtube = self._get_service()
        cur = youtube.videos().list(part="snippet", id=pub.youtube_video_id).execute()
        items = cur.get("items") or []
        if not items:
            raise RuntimeError(f"YouTube video {pub.youtube_video_id} not found on connected channel.")
        snip = dict(items[0].get("snippet") or {})
        snip["description"] = rich_desc
        youtube.videos().update(part="snippet", body={"id": pub.youtube_video_id, "snippet": snip}).execute()
        return rich_desc

    @staticmethod
    def _wait_for_processing(
        youtube: Any,
        video_id: str,
        *,
        poll_interval_sec: float,
        max_attempts: int,
    ) -> bool:
        for _ in range(max_attempts):
            resp = youtube.videos().list(part="processingDetails", id=video_id).execute()
            items = resp.get("items", [])
            if items:
                status = items[0].get("processingDetails", {}).get("processingStatus")
                if status == "succeeded":
                    return True
                if status in ("failed", "terminated"):
                    return False
            if poll_interval_sec > 0:
                time.sleep(poll_interval_sec)
        return False


def cleanup_job_media(
    job_id: str,
    work_dir: Path,
    *,
    settings: Settings | None = None,
    keep_meta: bool = False,
) -> int:
    """Reclaim disk space by removing heavy rendered media/clips/cache for a job.

    When `keep_meta=True` (after YouTube upload), heavy MP4s, intermediate clips, audio,
    and AI plates are deleted while keeping `script.json`, `qa_report.json`, `job_meta.json`,
    and `thumbnail.png` so analytics & history stay intact in OS Studio.
    """
    cfg = settings or Settings()
    freed_bytes = 0

    def _dir_size(p: Path) -> int:
        if not p.exists():
            return 0
        if p.is_file():
            try:
                return p.stat().st_size
            except OSError:
                return 0
        total = 0
        for f in p.rglob("*"):
            if f.is_file():
                try:
                    total += f.stat().st_size
                except OSError:
                    pass
        return total

    # Always clean matching RicksClips episode folder if present
    ep_dir = cfg.workspace_dir / "ricksclips-v11-kit" / "episodes" / job_id
    if ep_dir.exists() and ep_dir.is_dir():
        freed_bytes += _dir_size(ep_dir)
        shutil.rmtree(ep_dir, ignore_errors=True)

    wdir = Path(work_dir)
    if not wdir.exists():
        return freed_bytes

    if not keep_meta:
        out_root = cfg.output_dir.resolve()
        try:
            resolved_w = wdir.resolve()
            if out_root in resolved_w.parents or resolved_w.parent == out_root:
                freed_bytes += _dir_size(resolved_w)
                shutil.rmtree(resolved_w, ignore_errors=True)
        except Exception:
            pass
        return freed_bytes

    # keep_meta=True: delete heavy MP4s and intermediate asset/clip directories
    heavy_dirs = ("clips_pro", "assets_pro", "audio", "media", "clips", "frames", "renders", "visuals")
    for dn in heavy_dirs:
        dp = wdir / dn
        if dp.exists() and dp.is_dir():
            freed_bytes += _dir_size(dp)
            shutil.rmtree(dp, ignore_errors=True)
    for mp4 in list(wdir.glob("*.mp4")) + list(wdir.glob("*.wav")) + list(wdir.glob("*.mkv")):
        try:
            freed_bytes += mp4.stat().st_size
            mp4.unlink(missing_ok=True)
        except OSError:
            pass

    meta_p = wdir / "job_meta.json"
    try:
        meta_doc = json.loads(meta_p.read_text(encoding="utf-8")) if meta_p.exists() else {}
        if isinstance(meta_doc, dict):
            meta_doc["media_purged_after_upload"] = True
            meta_doc["freed_bytes"] = int(meta_doc.get("freed_bytes", 0)) + freed_bytes
            meta_p.write_text(json.dumps(meta_doc, indent=2), encoding="utf-8")
    except Exception:
        pass
    return freed_bytes


def purge_all_uploaded_media(settings: Settings) -> dict[str, Any]:
    """Purge heavy media for all already-published YouTube jobs to reclaim disk space."""
    js = JobStore(settings.db_path)
    ps = PublishStore(settings.db_path)
    pub_ids = {p.job_id for p in ps.list_published_videos(limit=500)}
    freed = 0
    purged_jobs: list[str] = []
    for j in js.list_jobs(limit=500):
        if j.job_id in pub_ids:
            got = cleanup_job_media(j.job_id, Path(j.work_dir), settings=settings, keep_meta=True)
            if got > 0:
                freed += got
                purged_jobs.append(j.job_id)
    return {"purged_count": len(purged_jobs), "freed_mb": round(freed / (1024 * 1024), 2), "job_ids": purged_jobs}


def get_storage_summary(settings: Settings) -> dict[str, Any]:
    """Return live free disk space (C: & D:), output size, and Disk-D 3D Vault stats."""
    out_bytes = 0
    if settings.output_dir.exists():
        for f in settings.output_dir.rglob("*"):
            if f.is_file():
                try:
                    out_bytes += f.stat().st_size
                except OSError:
                    pass
    ep_bytes = 0
    ep_root = settings.workspace_dir / "ricksclips-v11-kit" / "episodes"
    if ep_root.exists():
        for f in ep_root.rglob("*"):
            if f.is_file():
                try:
                    ep_bytes += f.stat().st_size
                except OSError:
                    pass

    drives: dict[str, float] = {}
    for drv in (Path("C:/"), Path("D:/")):
        if drv.exists():
            try:
                usage = shutil.disk_usage(drv)
                drives[drv.drive.rstrip(":")] = round(usage.free / (1024 ** 3), 2)
            except OSError:
                pass

    vault_assets = 0
    vault_manifest = Path(r"D:\AIStudio\3d_vault\vault_manifest.json")
    if vault_manifest.exists():
        try:
            vault_assets = int((json.loads(vault_manifest.read_text(encoding="utf-8")).get("summary") or {}).get("total_indexed", 0))
        except Exception:
            pass

    return {
        "output_mb": round(out_bytes / (1024 * 1024), 1),
        "episodes_mb": round(ep_bytes / (1024 * 1024), 1),
        "drives_free_gb": drives,
        "vault_assets": vault_assets,
    }
