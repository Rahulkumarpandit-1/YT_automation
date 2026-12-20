"""Free, zero-key grounded research and vetted media discovery for CreatorOS."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable
from urllib.parse import quote

import httpx

from creatoros.models import MediaCandidate, ResearchDossier, SourceFact

USER_AGENT = "CreatorOS/0.1 (Educational YouTube Research Pipeline; https://localhost)"
ALLOWED_WIKIMEDIA_LICENSES = ("public domain", "cc0", "cc-by", "cc by", "nasa", "pd-")


def _clean_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text).strip()


def _split_sentences(text: str, min_len: int = 45, max_items: int = 12) -> list[str]:
    raw = re.split(r"(?<=[.!?])\s+", text.replace("\n", " ").strip())
    out: list[str] = []
    for sent in raw:
        s = re.sub(r"\s+", " ", sent).strip()
        if len(s) >= min_len and not s.startswith(("See also", "References")):
            out.append(s)
        if len(out) >= max_items:
            break
    return out


def _is_safe_license(license_text: str) -> bool:
    low = license_text.lower()
    if "noncommercial" in low or "nc" in re.split(r"[\s\-_/]+", low) or "nd" in re.split(r"[\s\-_/]+", low):
        return False
    return any(tok in low for tok in ALLOWED_WIKIMEDIA_LICENSES)


_QUERY_STOPWORDS = {
    "what", "would", "happen", "if", "the", "a", "an", "why", "how", "when", "where", "who",
    "does", "do", "did", "can", "is", "are", "was", "were", "could", "should", "suddenly",
    "disappeared", "disappear", "vanished", "vanish", "happens", "into", "from", "with", "for",
    "you", "your", "only", "just", "step", "effects", "inside", "days", "day", "hours", "minutes",
    "seconds", "years", "drank", "drink", "drinking", "stopped", "stop", "hold", "holding",
}


def _extract_core_query(topic: str) -> str:
    low = (topic or "").lower()
    if ("only water" in low or "sirf pani" in low or "sirf paani" in low) and any(k in low for k in ("day", "days", "din", "fast", "drank", "drink")):
        return "Starvation response"
    if "hold" in low and "breath" in low:
        return "apnea hypoxia hypercapnia"
    if "sleep" in low and any(k in low for k in ("stop", "without", "no ", "days", "hours")):
        return "sleep deprivation"
    tokens = [t for t in re.findall(r"[a-zA-Z0-9]+", low) if len(t) >= 3 and t not in _QUERY_STOPWORDS]
    return " ".join(tokens[:4]) if tokens else topic


class TopicResearcher:
    """Fetches grounded facts and public/CC-licensed visual candidates."""

    def __init__(
        self,
        *,
        pexels_api_key: str = "",
        timeout_sec: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.pexels_api_key = pexels_api_key.strip()
        self.timeout_sec = timeout_sec
        self._external_client = client

    def _get_client(self) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        return httpx.Client(
            timeout=self.timeout_sec,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    def _fetch_wikipedia(self, client: httpx.Client, topic: str) -> tuple[str, str, list[SourceFact], list[MediaCandidate]]:
        core_q = _extract_core_query(topic)
        search_resp = client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": core_q,
                "srlimit": 5,
                "format": "json",
            },
        )
        search_resp.raise_for_status()
        hits = search_resp.json().get("query", {}).get("search", [])
        if not hits and core_q != topic:
            search_resp = client.get(
                "https://en.wikipedia.org/w/api.php",
                params={"action": "query", "list": "search", "srsearch": topic, "srlimit": 3, "format": "json"},
            )
            if search_resp.status_code == 200:
                hits = search_resp.json().get("query", {}).get("search", [])

        core_toks = set(core_q.lower().split())
        title = topic
        if hits:
            def _hit_score(h: dict) -> float:
                htitle = str(h.get("title", "")).lower()
                hsnip = _clean_html(str(h.get("snippet", ""))).lower()
                t_overlap = sum(2.0 for tok in core_toks if tok in htitle.split())
                sub_overlap = sum(1.0 for tok in core_toks if tok in htitle)
                s_overlap = sum(0.3 for tok in core_toks if tok in hsnip)
                fiction_pen = -3.0 if any(k in htitle or k in hsnip for k in ("fiction", "novel", "film", "album", "episode")) else 0.0
                return t_overlap + sub_overlap + s_overlap + fiction_pen

            best_hit = max(hits, key=_hit_score)
            title = best_hit["title"]

        sum_resp = client.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}"
        )
        summary_text = ""
        canonical = title
        page_url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
        media: list[MediaCandidate] = []

        if sum_resp.status_code == 200:
            data = sum_resp.json()
            canonical = data.get("title", title)
            summary_text = data.get("extract", "")
            page_url = data.get("content_urls", {}).get("desktop", {}).get("page", page_url)
            orig_img = data.get("originalimage", {})
            if orig_img.get("source") and not orig_img["source"].lower().endswith(".svg"):
                media.append(
                    MediaCandidate(
                        asset_id="wiki_lead",
                        provider="wikipedia",
                        media_type="image",
                        url=orig_img["source"],
                        title=canonical,
                        license_name="Wikipedia Lead Media (verify commons license)",
                        width=orig_img.get("width"),
                        height=orig_img.get("height"),
                    )
                )

        ext_resp = client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": 1,
                "exchars": 6000,
                "titles": canonical,
                "format": "json",
            },
        )
        ext_resp.raise_for_status()
        pages = ext_resp.json().get("query", {}).get("pages", {})
        full_extract = ""
        for p in pages.values():
            full_extract = p.get("extract", "") or full_extract

        sentences = _split_sentences(full_extract or summary_text, max_items=12)
        facts = [
            SourceFact(
                fact_id=f"f{i+1}",
                source_name="Wikipedia",
                source_url=page_url,
                claim=sent,
            )
            for i, sent in enumerate(sentences)
        ]
        return canonical, summary_text or (sentences[0] if sentences else topic), facts, media

    def _fetch_wikimedia_images(self, client: httpx.Client, query: str, limit: int = 6) -> list[MediaCandidate]:
        resp = client.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap",
                "gsrnamespace": 6,
                "gsrlimit": limit * 2,
                "prop": "imageinfo",
                "iiprop": "url|size|extmetadata|mime",
                "iiurlwidth": 1280,
                "format": "json",
            },
        )
        if resp.status_code != 200:
            return []

        pages = resp.json().get("query", {}).get("pages", {})
        candidates: list[MediaCandidate] = []
        for idx, page in enumerate(pages.values(), start=1):
            infos = page.get("imageinfo", [])
            if not infos:
                continue
            info = infos[0]
            mime = info.get("mime", "")
            if not mime.startswith("image/") or "svg" in mime:
                continue
            width = info.get("width") or 0
            height = info.get("height") or 0
            if width < 640 or height < 360:
                continue

            meta = info.get("extmetadata", {})
            lic = _clean_html(meta.get("LicenseShortName", {}).get("value", ""))
            if not lic or not _is_safe_license(lic):
                continue
            artist = _clean_html(meta.get("Artist", {}).get("value", ""))
            url = info.get("thumburl") or info.get("url")
            if not url:
                continue
            candidates.append(
                MediaCandidate(
                    asset_id=f"commons_{idx}",
                    provider="wikimedia",
                    media_type="image",
                    url=url,
                    title=page.get("title", "").removeprefix("File:"),
                    license_name=lic,
                    attribution=artist[:120],
                    width=width,
                    height=height,
                )
            )
            if len(candidates) >= limit:
                break
        return candidates

    def _fetch_wikimedia_videos(self, client: httpx.Client, query: str, limit: int = 4) -> list[MediaCandidate]:
        """Search Wikimedia Commons for licensed moving video files (webm/mp4/ogv)."""
        resp = client.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": f"{query} filetype:video",
                "gsrnamespace": 6,
                "gsrlimit": max(4, limit * 2),
                "prop": "imageinfo",
                "iiprop": "url|mime|size|extmetadata",
            },
        )
        if resp.status_code != 200:
            return []
        pages = resp.json().get("query", {}).get("pages", {})
        candidates: list[MediaCandidate] = []
        for pid, page in pages.items():
            ii = (page.get("imageinfo") or [{}])[0]
            url = str(ii.get("url") or "")
            mime = str(ii.get("mime") or "").lower()
            size = int(ii.get("size") or 0)
            if not url or not any(mime.startswith(p) for p in ("video/webm", "video/mp4")):
                continue
            if size > 28 * 1024 * 1024:
                continue
            extmeta = ii.get("extmetadata") or {}
            lic = str((extmeta.get("LicenseShortName") or {}).get("value") or "")
            if not _is_allowed_wikimedia_license(lic):
                continue
            title = str(page.get("title") or query).replace("File:", "")[:100]
            author = str((extmeta.get("Artist") or {}).get("value") or "Wikimedia Commons")
            author = re.sub(r"<[^>]+>", "", author).strip()[:80] or "Wikimedia Commons"
            candidates.append(
                MediaCandidate(
                    asset_id=f"wm_vid_{pid}",
                    provider="wikimedia",
                    media_type="video",
                    url=url,
                    title=title,
                    license_name=lic or "CC/PD",
                    attribution=author,
                )
            )
            if len(candidates) >= limit:
                break
        return candidates

    def _fetch_nasa_media(self, client: httpx.Client, query: str, limit: int = 4, *, media_type: str = "image,video") -> list[MediaCandidate]:
        resp = client.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": media_type},
        )
        if resp.status_code != 200:
            return []

        items = resp.json().get("collection", {}).get("items", [])
        candidates: list[MediaCandidate] = []
        for idx, item in enumerate(items, start=1):
            data = (item.get("data") or [{}])[0]
            mtype = str(data.get("media_type") or "image").lower()
            links = item.get("links") or []
            title_raw = str(data.get("title") or query)
            if mtype == "video" and any(skip in title_raw.lower() for skip in ("briefing", "press conference", "town hall", "q&a", "official nasa broadcast")):
                continue
            if mtype == "video" and item.get("href"):
                try:
                    c_resp = client.get(item["href"])
                    if c_resp.status_code == 200:
                        assets = c_resp.json()
                        mp4_url = (
                            next((u for u in assets if isinstance(u, str) and u.lower().endswith("~small.mp4")), None)
                            or next((u for u in assets if isinstance(u, str) and u.lower().endswith("~mobile.mp4")), None)
                            or next((u for u in assets if isinstance(u, str) and u.lower().endswith("~medium.mp4")), None)
                            or next((u for u in assets if isinstance(u, str) and u.lower().endswith(".mp4") and "~orig" not in u.lower()), None)
                        )
                        if mp4_url:
                            candidates.append(
                                MediaCandidate(
                                    asset_id=f"nasa_vid_{idx}",
                                    provider="nasa",
                                    media_type="video",
                                    url=mp4_url,
                                    title=data.get("title", query)[:100],
                                    license_name="NASA Public Domain",
                                    attribution="NASA",
                                )
                            )
                except Exception:
                    pass
            if media_type != "video":
                img_link = next((lk.get("href") for lk in links if lk.get("render") == "image"), None)
                if img_link:
                    candidates.append(
                        MediaCandidate(
                            asset_id=f"nasa_{idx}",
                            provider="nasa",
                            media_type="image",
                            url=img_link,
                            title=data.get("title", query)[:100],
                            license_name="NASA Public Domain",
                            attribution="NASA",
                        )
                    )
            if len(candidates) >= limit:
                break
        return candidates[:limit]

    def _fetch_pexels_videos(self, client: httpx.Client, query: str, limit: int = 3) -> list[MediaCandidate]:
        if not self.pexels_api_key:
            return []
        resp = client.get(
            "https://api.pexels.com/videos/search",
            params={"query": query, "per_page": limit, "orientation": "portrait"},
            headers={"Authorization": self.pexels_api_key},
        )
        if resp.status_code != 200:
            return []

        candidates: list[MediaCandidate] = []
        for idx, vid in enumerate(resp.json().get("videos", []), start=1):
            files = sorted(
                vid.get("video_files", []),
                key=lambda f: abs((f.get("width") or 0) - 1080),
            )
            mp4 = next((f for f in files if f.get("file_type") == "video/mp4"), None)
            if not mp4 or not mp4.get("link"):
                continue
            candidates.append(
                MediaCandidate(
                    asset_id=f"pexels_{idx}",
                    provider="pexels",
                    media_type="video",
                    url=mp4["link"],
                    title=f"Pexels stock clip: {query}",
                    license_name="Pexels Free License",
                    attribution=vid.get("user", {}).get("name", "Pexels"),
                    width=mp4.get("width"),
                    height=mp4.get("height"),
                )
            )
        return candidates

    def research(self, topic: str) -> ResearchDossier:
        """Gather grounded facts and vetted media candidates for a topic."""
        own_client = self._external_client is None
        client = self._get_client()
        try:
            canonical, summary, facts, wiki_media = self._fetch_wikipedia(client, topic)
            commons_media = self._fetch_wikimedia_images(client, canonical, limit=6)
            nasa_media = self._fetch_nasa_media(client, canonical, limit=4)
            pexels_media = self._fetch_pexels_videos(client, topic, limit=3)

            all_media = self._dedupe_media([*commons_media, *nasa_media, *pexels_media, *wiki_media])
            return ResearchDossier(
                topic=topic,
                canonical_title=canonical,
                summary=summary,
                facts=facts,
                media_candidates=all_media,
            )
        finally:
            if own_client:
                client.close()

    @staticmethod
    def _dedupe_media(items: Iterable[MediaCandidate]) -> list[MediaCandidate]:
        seen_urls: set[str] = set()
        out: list[MediaCandidate] = []
        for item in items:
            if item.url in seen_urls:
                continue
            seen_urls.add(item.url)
            out.append(item)
        return out

    def download_media(
        self,
        candidates: list[MediaCandidate],
        dest_dir: Path,
        max_assets: int = 6,
        min_width: int = 0,
    ) -> list[MediaCandidate]:
        """Download up to `max_assets` candidate images/videos into `dest_dir` with SHA-256 dedupe & `licenses.json`."""
        import io
        import json
        from PIL import Image

        dest_dir.mkdir(parents=True, exist_ok=True)
        own_client = self._external_client is None
        client = self._get_client()
        downloaded: list[MediaCandidate] = []
        seen_hashes: set[str] = set()
        licenses: list[dict] = []
        try:
            for cand in candidates:
                if len(downloaded) >= max_assets:
                    break
                url_low = cand.url.lower().split("?")[0]
                if cand.media_type == "video":
                    ext = ".webm" if url_low.endswith(".webm") else ".mp4"
                else:
                    ext = ".jpg"
                digest = hashlib.sha1(cand.url.encode("utf-8")).hexdigest()[:10]
                target = dest_dir / f"{cand.asset_id}_{digest}{ext}"
                if target.exists() and target.stat().st_size > 4096:
                    file_sha = hashlib.sha256(target.read_bytes()).hexdigest()
                    if file_sha in seen_hashes:
                        continue
                    seen_hashes.add(file_sha)
                    cand.local_path = str(target)
                    downloaded.append(cand)
                    licenses.append({
                        "asset_id": cand.asset_id,
                        "provider": cand.provider,
                        "media_type": cand.media_type,
                        "title": cand.title,
                        "url": cand.url,
                        "license_name": cand.license_name,
                        "attribution": cand.attribution,
                        "sha256": file_sha,
                        "local_path": str(target),
                    })
                    continue
                try:
                    if cand.media_type == "video":
                        try:
                            head_r = client.head(cand.url, follow_redirects=True, timeout=6.0)
                            cl = int(head_r.headers.get("content-length") or 0)
                            if cl > 28 * 1024 * 1024:
                                continue
                        except Exception:
                            pass
                    resp = client.get(cand.url)
                    if resp.status_code != 200 or len(resp.content) <= 4096:
                        continue
                    file_sha = hashlib.sha256(resp.content).hexdigest()
                    if file_sha in seen_hashes:
                        continue
                    ctype = resp.headers.get("content-type", "").lower()
                    if cand.media_type == "image":
                        if "html" in ctype or "svg" in ctype:
                            continue
                        with Image.open(io.BytesIO(resp.content)) as img:
                            if min_width and img.width < min_width:
                                continue
                            rgb = img.convert("RGB")
                            rgb.save(target, format="JPEG", quality=92)
                    else:
                        if "video" not in ctype and "octet-stream" not in ctype:
                            continue
                        if len(resp.content) > 28 * 1024 * 1024:
                            continue
                        target.write_bytes(resp.content)
                    seen_hashes.add(file_sha)
                    cand.local_path = str(target)
                    downloaded.append(cand)
                    licenses.append({
                        "asset_id": cand.asset_id,
                        "provider": cand.provider,
                        "media_type": cand.media_type,
                        "title": cand.title,
                        "url": cand.url,
                        "license_name": cand.license_name,
                        "attribution": cand.attribution,
                        "sha256": file_sha,
                        "local_path": str(target),
                    })
                except (httpx.HTTPError, OSError, ValueError):
                    continue
            if licenses:
                (dest_dir / "licenses.json").write_text(json.dumps(licenses, indent=2), encoding="utf-8")
        finally:
            if own_client:
                client.close()
        return downloaded

    def fetch_best_media_for_query(
        self,
        query: str,
        dest_dir: Path,
        *,
        prefer_video: bool = True,
        exclude_paths: set[str] | None = None,
        limit: int = 4,
    ) -> MediaCandidate | None:
        """Per-beat fallback discovery: fetch the best licensed NASA/Pexels/Wikimedia clip for one shot query."""
        q = (query or "").strip()
        if not q:
            return None
        dest_dir.mkdir(parents=True, exist_ok=True)
        excluded = {str(p) for p in (exclude_paths or set())}
        own_client = self._external_client is None
        client = self._get_client()
        try:
            candidates: list[MediaCandidate] = []
            # Video-first pass: real moving MP4/WebM clips (NASA -> Pexels -> Wikimedia)
            if prefer_video:
                try:
                    candidates.extend(self._fetch_nasa_media(client, q, limit=limit, media_type="video"))
                except Exception:
                    pass
                if self.pexels_api_key:
                    try:
                        candidates.extend(self._fetch_pexels_videos(client, q, limit=limit))
                    except Exception:
                        pass
            if prefer_video and not candidates:
                try:
                    candidates.extend(self._fetch_wikimedia_videos(client, q, limit=limit))
                except Exception:
                    pass
                if not candidates:
                    # Retry with the top 1-2 longest content keywords so narrow phrases still hit real WebM clips.
                    stop = {"the", "and", "for", "with", "from", "that", "this", "what", "when", "into", "over", "show", "real", "footage", "video"}
                    kws = [w for w in re.findall(r"[a-zA-Z0-9]+", q) if len(w) >= 4 and w.lower() not in stop]
                    if kws:
                        try:
                            candidates.extend(self._fetch_wikimedia_videos(client, kws[0], limit=limit))
                        except Exception:
                            pass
            # Only fall back to still images if no moving video clips exist
            if not candidates:
                try:
                    candidates.extend(self._fetch_nasa_media(client, q, limit=limit, media_type="image"))
                except Exception:
                    pass
                try:
                    candidates.extend(self._fetch_wikimedia_images(client, q, limit=limit))
                except Exception:
                    pass
            if not candidates:
                return None
            if prefer_video:
                candidates.sort(key=lambda c: 0 if c.media_type == "video" else 1)
            dl = self.download_media(candidates, dest_dir, max_assets=max(2, len(candidates)))
            for cand in dl:
                if cand.local_path and str(cand.local_path) not in excluded and Path(cand.local_path).exists():
                    return cand
            return None
        finally:
            if own_client:
                client.close()
