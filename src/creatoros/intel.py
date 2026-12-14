"""Phase 2: Channel Intelligence, ToS-compliant outlier analysis, and topic generator."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Iterable
from xml.etree import ElementTree as ET

import httpx

from creatoros.config import Settings
from creatoros.db import IntelStore
from creatoros.llm import LLMRouter
from creatoros.models import (
    ChannelRecord,
    ChannelVideoRecord,
    NicheIntelligenceReport,
    PatternRule,
    StoryMode,
    TopicIdea,
    TopicStatus,
)

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CreatorOS/0.1"
ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}


def parse_iso8601_duration(raw: str) -> int:
    """Convert YouTube ISO 8601 duration like 'PT1M23S' into total seconds."""
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", raw.strip())
    if not m:
        return 0
    hrs = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    secs = int(m.group(3) or 0)
    return hrs * 3600 + mins * 60 + secs


def _extract_handle_or_id(identifier: str) -> tuple[str | None, str | None]:
    raw = identifier.strip()
    if re.fullmatch(r"UC[\w-]{20,}", raw):
        return raw, None
    ch_match = re.search(r"youtube\.com/channel/(UC[\w-]+)", raw)
    if ch_match:
        return ch_match.group(1), None
    handle_match = re.search(r"(@[\w.\-]+)", raw)
    if handle_match:
        return None, handle_match.group(1)
    if not raw.startswith("http"):
        return None, f"@{raw.lstrip('@')}"
    return None, None


_NON_STORY_NOISE_RE = re.compile(
    r"\b(?:vs\.?|match\s+score|highlights|live\s+score|ipl|nfl|nba|fifa|election|poll\s+results|"
    r"stock\s+price|share\s+price|crypto|bitcoin\s+price|weather\s+forecast|horoscope|obituary|"
    r"net\s+worth|box\s+office|trailer\s+release|celebrity\s+gossip|divorce|patch\s+notes|"
    r"american\s+actor|actress|singer|rapper|footballer|cricketer|politician|youtuber|basketball\s+player)\b",
    re.IGNORECASE,
)


def _is_non_story_noise(title: str) -> bool:
    t = re.sub(r"\s+", " ", (title or "").strip())
    # Reject bare 1-3 word celebrity/sports names (must be a real curious premise/question/fact)
    if len(t) < 12 or len(t.split()) < 4:
        return True
    return bool(_NON_STORY_NOISE_RE.search(t))


class ChannelIntelligence:
    """Ingests public benchmark YouTube channels, computes outlier scores, and distills patterns."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.store = IntelStore(settings.db_path)
        self._external_client = client

    def _client(self) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        return httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}, follow_redirects=True)

    def resolve_channel(self, identifier: str) -> ChannelRecord:
        """Resolve @handle, URL, or UC... channel_id via YouTube Data API v3 or public canonical URL."""
        cid, handle = _extract_handle_or_id(identifier)
        own = self._external_client is None
        client = self._client()
        try:
            if self.settings.youtube_api_key:
                params: dict[str, str] = {
                    "part": "snippet,contentDetails,statistics",
                    "key": self.settings.youtube_api_key,
                }
                if cid:
                    params["id"] = cid
                elif handle:
                    params["forHandle"] = handle.lstrip("@")
                resp = client.get("https://www.googleapis.com/youtube/v3/channels", params=params)
                if resp.status_code == 200:
                    items = resp.json().get("items", [])
                    if items:
                        item = items[0]
                        return ChannelRecord(
                            channel_id=item["id"],
                            handle_or_url=identifier,
                            title=item.get("snippet", {}).get("title", identifier),
                            uploads_playlist_id=item.get("contentDetails", {})
                            .get("relatedPlaylists", {})
                            .get("uploads", ""),
                            subscriber_count=int(item["statistics"]["subscriberCount"])
                            if item.get("statistics", {}).get("subscriberCount")
                            else None,
                        )

            if cid:
                # Fetch official RSS feed title if no API key
                rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
                rss_resp = client.get(rss_url)
                title = cid
                if rss_resp.status_code == 200:
                    root = ET.fromstring(rss_resp.text)
                    t_el = root.find("atom:title", ATOM_NS)
                    if t_el is not None and t_el.text:
                        title = t_el.text.strip()
                return ChannelRecord(channel_id=cid, handle_or_url=identifier, title=title)

            target_url = identifier if identifier.startswith("http") else f"https://www.youtube.com/{handle or identifier}"
            page = client.get(target_url)
            page.raise_for_status()
            html_text = page.text
            canon = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]+)"', html_text)
            if not canon:
                canon = re.search(r'"externalId":"(UC[\w-]+)"', html_text)
            if not canon:
                raise ValueError(f"Could not resolve YouTube channel ID from: {identifier}")
            resolved_id = canon.group(1)
            title_m = re.search(r'<meta property="og:title" content="([^"]+)"', html_text)
            title = title_m.group(1) if title_m else (handle or resolved_id)
            return ChannelRecord(channel_id=resolved_id, handle_or_url=identifier, title=title)
        finally:
            if own:
                client.close()

    def sync_channel(
        self,
        identifier: str,
        *,
        max_videos: int = 15,
        fetch_transcripts: bool = True,
    ) -> tuple[ChannelRecord, list[ChannelVideoRecord]]:
        """Sync recent uploads for a channel (YouTube Data API v3 or zero-key official RSS)."""
        self.store.purge_expired_channel_videos(30)
        ch = self.resolve_channel(identifier)
        own = self._external_client is None
        client = self._client()
        try:
            if self.settings.youtube_api_key and ch.uploads_playlist_id:
                videos = self._fetch_via_api(client, ch, max_videos=max_videos)
            else:
                videos = self._fetch_via_rss(client, ch.channel_id, max_videos=max_videos)

            if fetch_transcripts:
                for vid in videos[: min(8, len(videos))]:
                    if not vid.hook_snippet:
                        vid.hook_snippet = self._fetch_hook_snippet(vid.video_id)

            self.store.upsert_channel_videos(videos)
            med = self.store.recompute_channel_outliers(ch.channel_id)
            ch.median_views = med
            ch.last_synced_at = datetime.now(timezone.utc)
            self.store.upsert_channel(ch)
            return ch, self.store.list_channel_videos(ch.channel_id, limit=max_videos)
        finally:
            if own:
                client.close()

    def _fetch_via_api(
        self, client: httpx.Client, ch: ChannelRecord, *, max_videos: int
    ) -> list[ChannelVideoRecord]:
        pl_resp = client.get(
            "https://www.googleapis.com/youtube/v3/playlistItems",
            params={
                "part": "contentDetails",
                "playlistId": ch.uploads_playlist_id,
                "maxResults": min(50, max_videos),
                "key": self.settings.youtube_api_key,
            },
        )
        pl_resp.raise_for_status()
        video_ids = [
            it["contentDetails"]["videoId"]
            for it in pl_resp.json().get("items", [])
            if it.get("contentDetails", {}).get("videoId")
        ]
        if not video_ids:
            return []

        vid_resp = client.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={
                "part": "snippet,contentDetails,statistics",
                "id": ",".join(video_ids),
                "key": self.settings.youtube_api_key,
            },
        )
        vid_resp.raise_for_status()
        out: list[ChannelVideoRecord] = []
        for item in vid_resp.json().get("items", []):
            sn = item.get("snippet", {})
            st = item.get("statistics", {})
            cd = item.get("contentDetails", {})
            thumbs = sn.get("thumbnails", {})
            thumb = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
            out.append(
                ChannelVideoRecord(
                    video_id=item["id"],
                    channel_id=ch.channel_id,
                    title=sn.get("title", ""),
                    description=(sn.get("description") or "")[:400],
                    published_at=datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00")),
                    duration_sec=parse_iso8601_duration(cd.get("duration", "")),
                    view_count=int(st["viewCount"]) if st.get("viewCount") is not None else None,
                    like_count=int(st["likeCount"]) if st.get("likeCount") is not None else None,
                    comment_count=int(st["commentCount"]) if st.get("commentCount") is not None else None,
                    thumbnail_url=thumb,
                )
            )
        return out

    def _fetch_via_rss(self, client: httpx.Client, channel_id: str, *, max_videos: int) -> list[ChannelVideoRecord]:
        resp = client.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}")
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        out: list[ChannelVideoRecord] = []
        for entry in root.findall("atom:entry", ATOM_NS)[:max_videos]:
            vid_el = entry.find("yt:videoId", ATOM_NS)
            title_el = entry.find("atom:title", ATOM_NS)
            pub_el = entry.find("atom:published", ATOM_NS)
            group = entry.find("media:group", ATOM_NS)
            desc_el = group.find("media:description", ATOM_NS) if group is not None else None
            thumb_el = group.find("media:thumbnail", ATOM_NS) if group is not None else None
            if vid_el is None or not vid_el.text:
                continue
            pub_dt = (
                datetime.fromisoformat(pub_el.text.replace("Z", "+00:00"))
                if pub_el is not None and pub_el.text
                else datetime.now(timezone.utc)
            )
            out.append(
                ChannelVideoRecord(
                    video_id=vid_el.text.strip(),
                    channel_id=channel_id,
                    title=(title_el.text or "").strip() if title_el is not None else "",
                    description=((desc_el.text or "").strip()[:400]) if desc_el is not None else "",
                    published_at=pub_dt,
                    thumbnail_url=thumb_el.attrib.get("url", "") if thumb_el is not None else "",
                )
            )
        return out

    @staticmethod
    def _fetch_hook_snippet(video_id: str, max_seconds: float = 28.0) -> str:
        """Fetch opening ~28s transcript hook using youtube-transcript-api v1.2+."""
        try:
            from youtube_transcript_api import YouTubeTranscriptApi

            ytt = YouTubeTranscriptApi()
            transcript = ytt.fetch(video_id, languages=["en", "en-US", "en-GB"])
            parts: list[str] = []
            for seg in transcript:
                if float(seg.start) > max_seconds:
                    break
                txt = seg.text.replace("\n", " ").strip()
                if txt:
                    parts.append(txt)
            return " ".join(parts)[:320]
        except Exception:
            return ""

    def generate_insights(
        self,
        *,
        niche: str = "Extreme Engineering, Disasters & Hidden Turning Points",
        limit_videos: int = 20,
    ) -> tuple[list[PatternRule], list[TopicIdea]]:
        """Distill generalized strategy patterns and original topic ideas from synced videos."""
        videos = self.store.list_channel_videos(limit=limit_videos)
        if not videos:
            raise ValueError("No benchmark channel videos synced yet. Sync at least one channel first.")

        channels = {c.channel_id: c.title for c in self.store.list_channels()}
        summary_rows = [
            {
                "channel": channels.get(v.channel_id, v.channel_id),
                "title": v.title,
                "duration_sec": v.duration_sec,
                "view_count": v.view_count,
                "outlier_score": v.outlier_score,
                "hook_snippet": v.hook_snippet,
            }
            for v in videos
        ]

        system_prompt = (
            "You are a YouTube growth strategist. Analyze benchmark titles, outlier scores, and opening hooks. "
            "CRITICAL: Never copy competitor scripts or titles verbatim. Extract ONLY generalized structural rules "
            "(hook mechanics, curiosity gaps, pacing, visual framing) and propose ORIGINAL adjacent topic ideas."
        )
        user_prompt = (
            f"NICHE: {niche}\n"
            f"BENCHMARK DATA:\n{summary_rows}\n\n"
            "Return strict JSON matching:\n"
            "{\n"
            '  "patterns": [\n'
            '    {"pattern_type": "hook|title|visual|pacing", "title": "short rule name", "guidance": "actionable rule <= 180 chars", "confidence": 0.85}\n'
            "  ],\n"
            '  "topic_ideas": [\n'
            '    {"topic": "concise searchable topic for Wikipedia/NASA research", "angle": "visceral tension angle", "hook_concept": "opening 1-sentence hook", "source_channel_title": "inspiration channel", "score": 0.9}\n'
            "  ]\n"
            "}"
        )

        router = LLMRouter(self.settings)
        try:
            data, _ = router.complete_json(system_prompt, user_prompt)
            patterns = self._parse_patterns(data.get("patterns", []), niche)
            ideas = self._parse_topics(data.get("topic_ideas", []))
        except Exception:
            patterns, ideas = self._deterministic_fallback_insights(videos, channels, niche)
        finally:
            router.close()

        self.store.save_patterns(patterns)
        self.store.add_topic_ideas(ideas)
        return patterns, ideas

    def analyze_niche(
        self,
        niche: str,
        *,
        language: str = "en",
        story_mode_hint: str = "auto",
    ) -> NicheIntelligenceReport:
        """Analyze any niche (with or without synced channels), distill rules & viral topic ideas."""
        clean_niche = (niche or "What-If Stories & Mind-Blowing Twists").strip()[:120]
        videos = self.store.list_channel_videos(limit=12)
        bench_context = [
            {"title": v.title, "views": v.view_count, "outlier": v.outlier_score}
            for v in videos[:8]
        ]

        system_prompt = (
            "You are an elite YouTube Shorts Niche & Retention Strategist. "
            "Analyze the target niche's audience psychology, scroll-stop hooks, animation/visual tropes, "
            "best vocal tone, and generate 5 high-retention ORIGINAL story ideas."
        )
        user_prompt = (
            f"NICHE: {clean_niche}\nLANGUAGE: {language}\nGENRE HINT: {story_mode_hint}\n"
            + (f"BENCHMARK DATA:\n{bench_context}\n\n" if bench_context else "")
            + "Return strict JSON matching:\n"
            "{\n"
            '  "demand_score": 85,\n'
            '  "competition_level": "LOW|MEDIUM|HIGH",\n'
            '  "recommended_story_mode": "whatif|twist_story|comedy_skit|horror|mystery|true_story|movie_series",\n'
            '  "recommended_voice": "Puck|Zephyr|Roger|Fable|Fenrir|Orus|Charon|Aoede|Kore",\n'
            '  "viewer_psychology": "2 crisp sentences on why viewers click & finish watching",\n'
            '  "winning_hooks": ["hook formula 1", "hook formula 2", "hook formula 3"],\n'
            '  "visual_tropes": ["prop/camera trope 1", "prop/camera trope 2"],\n'
            '  "patterns": [\n'
            '    {"pattern_type": "hook|title|visual|pacing", "title": "...", "guidance": "...", "confidence": 0.9}\n'
            "  ],\n"
            '  "topic_ideas": [\n'
            '    {"topic": "vivid 1-sentence story premise", "angle": "twist/emotion angle", "hook_concept": "<14 word Beat-1 scroll-stop hook", "score": 0.92}\n'
            "  ]\n"
            "}"
        )

        router = LLMRouter(self.settings)
        data: dict | None = None
        try:
            data, _ = router.complete_json(system_prompt, user_prompt)
        except Exception:
            data = None
        finally:
            router.close()

        low = clean_niche.lower()
        if not data:
            rec_mode = (
                StoryMode.HORROR if any(k in low for k in ("horror", "scary", "3 am", "ghost", "creepy"))
                else (StoryMode.COMEDY_SKIT if any(k in low for k in ("funny", "comedy", "skit", "office", "meme"))
                else (StoryMode.TRUE_STORY if any(k in low for k in ("true", "history", "science", "space", "heist"))
                else StoryMode.WHATIF))
            )
            rec_voice = "Fenrir" if rec_mode == StoryMode.HORROR else ("Orus" if rec_mode == StoryMode.TRUE_STORY else "Puck")
            if (language or "en").strip().lower() == "hi":
                fallback_topics = {
                    StoryMode.HORROR: [
                        "रात ठीक 3:14 बजे मेरा स्मार्ट फ्रिज मेरे ही घर के दरवाज़े का लाइव वीडियो दिखाने लगा",
                        "किराए के कमरे में आईने के पीछे वाला बंद दरवाज़ा रात 3 बजे अपने आप खुल जाता है",
                        "नाइट शिफ्ट गार्ड ने देखा मॉल का हर पुतला धीरे-धीरे उसकी तरफ़ मुड़ रहा है",
                        "जब घर में कोई नहीं था तो स्मार्ट स्पीकर ने पीछे से सवाल का जवाब दिया",
                        "दीवार पर टंगी हर फोटो हर रात दरवाज़े के एक इंच करीब सरक जाती है",
                    ],
                    StoryMode.COMEDY_SKIT: [
                        "बॉस ने अप्रैल फूल पर मीटिंग रूम में सच बोलने वाली AI मशीन लगा दी",
                        "जूनियर डेवलपर ने गलती से सर्वर उड़ाया और इल्ज़ाम कॉफ़ी मशीन पर डाल दिया",
                        "आखिरी पिज़्ज़ा स्लाइस बचाने के लिए दोस्त ने पूरा प्रेजेंटेशन बना दिया",
                        "जब भी मीटिंग में कोई 'क्विक सिंक' बोलता, उसकी कुर्सी दो इंच छोटी हो जाती",
                        "रूममेट ने ऐसा स्मार्ट फ्रिज लगाया जो सब्ज़ी खाए बिना दरवाज़ा नहीं खोलता",
                    ],
                }.get(
                    rec_mode,
                    [
                        "क्या हो अगर एक छोटी कैंडी चखने से किसी और की यादें आपकी हो जाएँ",
                        "जब भी आप छोटा झूठ बोलें, आपके सिर के ऊपर चमकीला सबटाइटल चलने लगे",
                        "क्या हो अगर आपके बैंक बैलेंस से तय हो कि आप बिल्डिंग के किस फ्लोर पर रहेंगे",
                        "क्या हो अगर हर किसी के घर के पीछे असली पैसों का पेड़ उग आए",
                        "एक डिलीवरी बॉय को दस साल बाद खुद के नाम का अनजान पार्सल मिला",
                    ],
                )
            else:
                fallback_topics = {
                    StoryMode.HORROR: [
                        "A night-shift guard realizes the elevator stops on floor 13 only when he breathes",
                        "Every family photo on the wall moves one inch closer to the door each night",
                        "A smart speaker answers a question nobody in the empty house asked",
                        "The ring camera sends a motion alert from inside the locked closet",
                        "You buy a vintage mirror that reflects the room 30 seconds in the future",
                    ],
                    StoryMode.COMEDY_SKIT: [
                        "A strict boss installs an AI lie detector in the Monday meeting on April Fools Day",
                        "An intern accidentally puts the office coffee machine in control of company payroll",
                        "Every time someone says 'quick sync', their chair shrinks by two inches",
                        "A roommate installs a smart fridge that locks the door until you eat a vegetable",
                        "Two coworkers try to blame a deleted production database on the office printer",
                    ],
                    StoryMode.TRUE_STORY: [
                        "The con artist who literally sold the Eiffel Tower twice for scrap metal",
                        "Why Australia declared war on 20,000 emus with machine guns and lost",
                        "The merchant who shipped warming pans to the tropics and got rich anyway",
                        "How a single typosquat almost grounded a billion-dollar satellite launch",
                        "The forgotten inventor whose coffee pot accidentally created the webcam",
                    ],
                }.get(
                    rec_mode,
                    [
                        "What if a tiny pill let you pause time, but aged your shadow twice as fast",
                        "Every time you tell a white lie, a neon caption appears over your head",
                        "A bakery starts selling chocolate mints that unlock someone else's happiest memory",
                        "What if everyone got paid $500 an hour just to sit in complete silence",
                        "A delivery driver finds an unmarked parcel addressed to himself ten years from now",
                    ],
                )
            data = {
                "demand_score": 84,
                "competition_level": "MEDIUM",
                "recommended_story_mode": rec_mode.value,
                "recommended_voice": rec_voice,
                "viewer_psychology": f"Viewers in '{clean_niche}' stay until the end for instant curiosity gaps, fast visual reactions, and an ironic final twist.",
                "winning_hooks": [
                    "Drop straight into conflict in <12 words ('Nobody noticed the glowing jar until...')",
                    "Visual contrast rule: pair expressive close-ups with concrete props on screen",
                    "Escalate twice ('At first... But then... Turns out...') inside 35 seconds",
                ],
                "visual_tropes": [
                    "Close-up wide-eyed reaction cut right when the twist hits",
                    "Signature hero prop (jar, lie detector, fridge, coffee machine) centered between cast",
                ],
                "patterns": [
                    {"pattern_type": "hook", "title": "Instant 3-Second Conflict", "guidance": "Start Beat 1 mid-action in <=14 words with a concrete prop or twist.", "confidence": 0.9},
                    {"pattern_type": "pacing", "title": "Cause-and-Effect Escalation", "guidance": "Connect every beat with But/So/Then and switch camera framing every scene.", "confidence": 0.88},
                    {"pattern_type": "visual", "title": "Hero Object Staging", "guidance": "Put the key story object directly in scene and trigger character cues on keywords.", "confidence": 0.86},
                ],
                "topic_ideas": [
                    {
                        "topic": t,
                        "angle": f"High-retention {rec_mode.value} arc with ironic twist",
                        "hook_concept": f"{t.split(',')[0][:85]}.",
                        "score": round(0.94 - i * 0.03, 2),
                    }
                    for i, t in enumerate(fallback_topics)
                ],
            }

        patterns = self._parse_patterns(data.get("patterns", []), clean_niche)
        ideas = self._parse_topics(data.get("topic_ideas", []))
        if patterns:
            self.store.save_patterns(patterns)
        if ideas:
            self.store.add_topic_ideas(ideas)

        try:
            rec_mode_enum = StoryMode(str(data.get("recommended_story_mode") or "twist_story"))
        except ValueError:
            rec_mode_enum = StoryMode.TWIST_STORY
        comp = str(data.get("competition_level") or "MEDIUM").upper()
        if comp not in ("LOW", "MEDIUM", "HIGH"):
            comp = "MEDIUM"
        return NicheIntelligenceReport(
            niche=clean_niche,
            demand_score=max(0, min(100, int(data.get("demand_score", 82)))),
            competition_level=comp,  # type: ignore[arg-type]
            recommended_story_mode=rec_mode_enum,
            recommended_voice=str(data.get("recommended_voice") or "Puck")[:32],
            viewer_psychology=str(data.get("viewer_psychology") or "")[:360],
            winning_hooks=[str(x)[:160] for x in (data.get("winning_hooks") or [])[:4] if str(x).strip()],
            visual_tropes=[str(x)[:160] for x in (data.get("visual_tropes") or [])[:4] if str(x).strip()],
            patterns=patterns,
            topic_ideas=ideas,
        )

    @staticmethod
    def _parse_patterns(raw_list: Iterable[dict], niche: str) -> list[PatternRule]:
        out: list[PatternRule] = []
        valid_types = {"hook", "title", "visual", "pacing"}
        for item in raw_list:
            ptype = item.get("pattern_type", "hook")
            if ptype not in valid_types:
                ptype = "hook"
            title = str(item.get("title", "")).strip()[:80]
            guidance = str(item.get("guidance", "")).strip()[:240]
            if not title or not guidance:
                continue
            pid = hashlib.sha1(f"{niche}:{ptype}:{title}".encode()).hexdigest()[:12]
            conf = float(item.get("confidence", 0.8))
            out.append(
                PatternRule(
                    pattern_id=pid,
                    niche=niche,
                    pattern_type=ptype,
                    title=title,
                    guidance=guidance,
                    confidence=max(0.0, min(1.0, conf)),
                )
            )
        return out

    @staticmethod
    def _parse_topics(raw_list: Iterable[dict]) -> list[TopicIdea]:
        out: list[TopicIdea] = []
        for item in raw_list:
            topic = str(item.get("topic", "")).strip()[:100]
            angle = str(item.get("angle", "")).strip()[:180]
            hook = str(item.get("hook_concept", "")).strip()[:200]
            if not topic:
                continue
            tid = hashlib.sha1(topic.lower().encode()).hexdigest()[:12]
            out.append(
                TopicIdea(
                    topic_id=tid,
                    topic=topic,
                    angle=angle or "Engineering turning point breakdown",
                    hook_concept=hook or f"One overlooked detail behind {topic} changed everything.",
                    source_channel_title=str(item.get("source_channel_title", ""))[:80],
                    score=float(item.get("score", 0.75)),
                    status=TopicStatus.PENDING,
                )
            )
        return out

    @staticmethod
    def _deterministic_fallback_insights(
        videos: list[ChannelVideoRecord],
        channels: dict[str, str],
        niche: str,
    ) -> tuple[list[PatternRule], list[TopicIdea]]:
        patterns = [
            PatternRule(
                pattern_id="default_hook_1",
                niche=niche,
                pattern_type="hook",
                title="Lead With Specific Stakes in Beat 1",
                guidance="Open in the middle of the failure or anomaly with concrete numbers before explaining background.",
                confidence=0.85,
            ),
            PatternRule(
                pattern_id="default_pacing_1",
                niche=niche,
                pattern_type="pacing",
                title="Cut Visually Every 3-5 Seconds",
                guidance="Alternate archival imagery with callout cards and split diagrams to prevent static fatigue.",
                confidence=0.82,
            ),
        ]
        ideas: list[TopicIdea] = []
        for idx, v in enumerate(videos[:3]):
            clean_title = re.sub(r"#\w+", "", v.title).strip()[:60]
            tid = hashlib.sha1(f"fallback:{v.video_id}".encode()).hexdigest()[:12]
            ideas.append(
                TopicIdea(
                    topic_id=tid,
                    topic=clean_title or f"Engineering Case {idx + 1}",
                    angle="Root-cause breakdown from primary engineering records",
                    hook_concept=f"Why {clean_title} happened faster than anyone predicted.",
                    source_channel_title=channels.get(v.channel_id, ""),
                    score=float(v.outlier_score or (0.8 - idx * 0.1)),
                )
            )
        return patterns, ideas

    def discover_live_trends(
        self,
        *,
        niche: str = "What-If Stories & Mind-Blowing Concepts",
        language: str = "en",
        max_topics: int = 6,
        exclude_topics: set[str] | None = None,
    ) -> list[TopicIdea]:
        """Mine free live public trend feeds (Google Trends RSS, Reddit JSON, Wikipedia Featured) into fresh animated story hooks."""
        import hashlib
        import re
        import xml.etree.ElementTree as ET
        from datetime import datetime, timezone

        excluded_norm = {
            re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", str(t).lower()).strip()
            for t in (exclude_topics or set())
            if str(t).strip()
        }
        raw_signals: list[dict[str, str | int]] = []
        is_hindi = str(language or "en").lower().startswith("hi")
        geo = "IN" if is_hindi else "US"

        def _fetch_text_or_json(client: httpx.Client, url: str) -> httpx.Response:
            return client.get(
                url,
                headers={"User-Agent": "CreatorOS-TrendScout/1.0 (https://github.com/creatoros)"},
                timeout=6.0,
                follow_redirects=True,
            )

        owned_client = self._external_client is None
        client = self._client()
        try:
            # 1. Google Trends daily RSS feed
            try:
                resp = _fetch_text_or_json(client, f"https://trends.google.com/trending/rss?geo={geo}")
                if resp.status_code == 200 and resp.text.strip():
                    root = ET.fromstring(resp.text)
                    for item in root.findall(".//item")[:8]:
                        t_el = item.find("title")
                        title = (t_el.text or "").strip() if t_el is not None else ""
                        if len(title) >= 4:
                            raw_signals.append({"source": f"GoogleTrends({geo})", "title": title, "score": 92})
            except Exception:
                pass

            # 2. Public Reddit high-curiosity / weird-fact / psychology feeds (top this week -> higher quality than daily noise)
            for sub in ("todayilearned", "Damnthatsinteresting", "explainlikeimfive", "Showerthoughts"):
                try:
                    resp = _fetch_text_or_json(client, f"https://www.reddit.com/r/{sub}/top.json?t=week&limit=6")
                    if resp.status_code == 200:
                        posts = ((resp.json().get("data") or {}).get("children")) or []
                        for ch in posts[:6]:
                            d = ch.get("data") or {}
                            if d.get("over_18") or d.get("stickied"):
                                continue
                            title = str(d.get("title") or "").strip()
                            for prefix in ("TIL that ", "TIL ", "til ", "ELI5: ", "ELI5 "):
                                if title.startswith(prefix):
                                    title = title[len(prefix):].strip()
                            if 14 <= len(title) <= 180 and not _is_non_story_noise(title):
                                ups = int(d.get("ups") or 100)
                                raw_signals.append({"source": f"Reddit(r/{sub})", "title": title, "score": min(98, 72 + ups // 500)})
                except Exception:
                    pass

            # 3. Wikipedia Daily Most-Read & Science/History Curiosities
            try:
                now_d = datetime.now(timezone.utc)
                wiki_url = f"https://en.wikipedia.org/api/rest_v1/feed/featured/{now_d:%Y/%m/%d}"
                resp = _fetch_text_or_json(client, wiki_url)
                if resp.status_code == 200:
                    articles = ((resp.json().get("mostread") or {}).get("articles")) or []
                    skip_titles = {"Main Page", "Special:Search", "Wikipedia"}
                    for art in articles[:8]:
                        norm_title = str(art.get("normalizedtitle") or art.get("title") or "").replace("_", " ").strip()
                        desc = str(art.get("description") or "").strip()
                        combo = f"{norm_title} ({desc})" if desc else norm_title
                        if norm_title and norm_title not in skip_titles and ":" not in norm_title and not _is_non_story_noise(combo):
                            raw_signals.append({"source": "WikipediaMostRead", "title": combo, "score": 84})
            except Exception:
                pass

            # 4. Curated Viral Shorts Archetype Signals (Everyday Paradox / Psychology Mirror / Engineering / True History)
            viral_bench = (
                [
                    {"source": "ViralArchetype(ObjectParadox)", "title": "Why airplane windows have a tiny pin-sized hole so cabins don't tear apart mid-air", "score": 96},
                    {"source": "ViralArchetype(PsychologyMirror)", "title": "The Doorway Effect: why your brain wipes your memory the second you walk into a room", "score": 95},
                    {"source": "ViralArchetype(PricingTrap)", "title": "Decoy Pricing: why movie theaters and coffee shops price the medium size right beside large", "score": 94},
                    {"source": "ViralArchetype(WhatIf)", "title": "What happens to your body and oceans if Earth stopped spinning for just 1 second", "score": 95},
                ]
                if not is_hindi
                else [
                    {"source": "ViralArchetype(ObjectParadox)", "title": "प्लेन की खिड़की में छोटा-सा छेद क्यों होता है जो हवा में जान बचाता है", "score": 96},
                    {"source": "ViralArchetype(PsychologyMirror)", "title": "Doorway Effect: कमरे में कदम रखते ही आपका दिमाग अचानक काम क्यों भूल जाता है", "score": 95},
                    {"source": "ViralArchetype(PricingTrap)", "title": "Decoy Pricing: मॉल और थिएटर मीडियम पॉपकॉर्न इतना महंगा क्यों रखते हैं", "score": 94},
                    {"source": "ViralArchetype(WhatIf)", "title": "अगर धरती सिर्फ 1 सेकंड के लिए घूमना बंद कर दे तो आपके साथ क्या होगा", "score": 95},
                ]
            )
            raw_signals.extend(viral_bench)
        finally:
            if owned_client:
                client.close()

        fresh_signals: list[dict[str, str | int]] = []
        seen_sig: set[str] = set()
        for sig in raw_signals:
            if _is_non_story_noise(str(sig["title"])):
                continue
            norm = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", str(sig["title"]).lower()).strip()
            if not norm or norm in excluded_norm or norm in seen_sig:
                continue
            seen_sig.add(norm)
            fresh_signals.append(sig)

        fresh_signals.sort(key=lambda s: int(s.get("score") or 0), reverse=True)
        if not fresh_signals:
            return []

        remixed: list[dict[str, str]] = []
        if getattr(self.settings, "groq_api_key", "") or getattr(self.settings, "gemini_api_key", ""):
            try:
                from creatoros.llm import LLMRouter

                router = LLMRouter(self.settings)
                lang_label = "natural Devanagari Hindi narration + Hinglish hook" if is_hindi else "punchy English"
                sys_p = (
                    f"You are a viral YouTube Shorts / Reels / TikTok strategist (RicksClips x Sambucha style, {lang_label}) for niche '{niche}'.\n"
                    f"From these verified curiosity signals, craft {max_topics} HIGH-RETENTION, 100% LOGICAL animated story premises.\n"
                    "EVERY idea MUST fit one of these 4 proven scroll-stopping archetypes:\n"
                    "1. EVERYDAY OBJECT / ENGINEERING PARADOX ('Why airplane windows are round + have a hole')\n"
                    "2. WEIRD TRUE HISTORY ('How a 1919 molasses tank flood moved faster than a train')\n"
                    "3. PSYCHOLOGY / HUMAN BRAIN GLITCH ('Why walking through a doorway wipes short-term memory')\n"
                    "4. CAUSE-AND-EFFECT 'WHAT IF' ('What physically happens if everyone freezes for 10 seconds')\n"
                    "STRICTLY BAN illogical sci-fi nonsense, politics, sports scores, or celebrity gossip! "
                    "Return ONLY JSON: "
                    '{"ideas": [{"topic": "<=14 word logical visual premise", "angle": "object_paradox|weird_history|psychology_mirror|what_if", "hook_concept": "<=12 word 3-sec scroll-stop hook", "source": "..."}]}'
                )
                usr_p = f"LIVE SIGNALS:\n{json.dumps(fresh_signals[:12], ensure_ascii=False)}"
                try:
                    parsed, _ = router.complete_json(sys_p, usr_p)
                finally:
                    router.close()
                for row in (parsed.get("ideas") or [])[:max_topics]:
                    if isinstance(row, dict) and str(row.get("topic") or "").strip():
                        remixed.append({
                            "topic": str(row["topic"]).strip()[:120],
                            "angle": str(row.get("angle") or "Live Trend Visual Story").strip()[:100],
                            "hook_concept": str(row.get("hook_concept") or row["topic"]).strip()[:140],
                            "source": str(row.get("source") or "LiveTrendScout").strip()[:60],
                        })
            except Exception:
                remixed = []

        if not remixed:
            for sig in fresh_signals[:max_topics]:
                t_raw = str(sig["title"]).strip()[:110]
                t_hook = f"What if {t_raw[0].lower() + t_raw[1:] if len(t_raw) > 1 else t_raw}" if not re.match(r"^(?:why|how|what)\b", t_raw.lower()) else t_raw
                remixed.append({
                    "topic": t_raw,
                    "angle": f"Live Trend ({sig['source']})",
                    "hook_concept": f"{t_hook}",
                    "source": str(sig["source"]),
                })

        out_ideas: list[TopicIdea] = []
        for idx, item in enumerate(remixed[:max_topics]):
            norm = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", item["topic"].lower()).strip()
            if not norm or norm in excluded_norm:
                continue
            excluded_norm.add(norm)
            out_ideas.append(
                TopicIdea(
                    topic_id=hashlib.sha1(item["topic"].lower().encode("utf-8")).hexdigest()[:12],
                    topic=item["topic"],
                    angle=item["angle"],
                    hook_concept=item["hook_concept"],
                    source_channel_title=item["source"],
                    score=round(max(0.80, 0.96 - idx * 0.02), 2),
                    status=TopicStatus.PENDING,
                )
            )
        if out_ideas:
            self.store.add_topic_ideas(out_ideas)
        return out_ideas
