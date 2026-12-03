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
        search_resp = client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": topic,
                "srlimit": 1,
                "format": "json",
            },
        )
        search_resp.raise_for_status()
        hits = search_resp.json().get("query", {}).get("search", [])
        title = hits[0]["title"] if hits else topic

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

    def _fetch_nasa_media(self, client: httpx.Client, query: str, limit: int = 4) -> list[MediaCandidate]:
        resp = client.get(
            "https://images-api.nasa.gov/search",
            params={"q": query, "media_type": "image"},
        )
        if resp.status_code != 200:
            return []

        items = resp.json().get("collection", {}).get("items", [])
        candidates: list[MediaCandidate] = []
        for idx, item in enumerate(items, start=1):
            data = (item.get("data") or [{}])[0]
            links = item.get("links") or []
            img_link = next((lk.get("href") for lk in links if lk.get("render") == "image"), None)
            if not img_link:
                continue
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
        return candidates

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

    def download_media(self, candidates: list[MediaCandidate], dest_dir: Path, max_assets: int = 6) -> list[MediaCandidate]:
        """Download up to `max_assets` candidate images/videos into `dest_dir`."""
        import io
        from PIL import Image

        dest_dir.mkdir(parents=True, exist_ok=True)
        own_client = self._external_client is None
        client = self._get_client()
        downloaded: list[MediaCandidate] = []
        try:
            for cand in candidates:
                if len(downloaded) >= max_assets:
                    break
                ext = ".mp4" if cand.media_type == "video" else ".jpg"
                digest = hashlib.sha1(cand.url.encode("utf-8")).hexdigest()[:10]
                target = dest_dir / f"{cand.asset_id}_{digest}{ext}"
                if target.exists() and target.stat().st_size > 4096:
                    cand.local_path = str(target)
                    downloaded.append(cand)
                    continue
                try:
                    resp = client.get(cand.url)
                    if resp.status_code != 200 or len(resp.content) <= 4096:
                        continue
                    ctype = resp.headers.get("content-type", "").lower()
                    if cand.media_type == "image":
                        if "html" in ctype or "svg" in ctype:
                            continue
                        with Image.open(io.BytesIO(resp.content)) as img:
                            rgb = img.convert("RGB")
                            rgb.save(target, format="JPEG", quality=92)
                    else:
                        if "video" not in ctype and "octet-stream" not in ctype:
                            continue
                        target.write_bytes(resp.content)
                    cand.local_path = str(target)
                    downloaded.append(cand)
                except (httpx.HTTPError, OSError, ValueError):
                    continue
        finally:
            if own_client:
                client.close()
        return downloaded
