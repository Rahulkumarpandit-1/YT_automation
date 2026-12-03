"""Unit tests for Wikipedia/Wikimedia/NASA grounded research and license filtering."""

import httpx
import respx

from creatoros.researcher import TopicResearcher, _is_safe_license


def test_license_filter_blocks_noncommercial_and_noderivs() -> None:
    assert _is_safe_license("CC BY-SA 4.0") is True
    assert _is_safe_license("Public domain") is True
    assert _is_safe_license("CC0") is True
    assert _is_safe_license("CC BY-NC-ND 4.0") is False
    assert _is_safe_license("CC BY-NC 3.0") is False


@respx.mock
def test_researcher_gathers_facts_and_filters_unsafe_media() -> None:
    respx.get("https://en.wikipedia.org/w/api.php").mock(
        side_effect=[
            httpx.Response(200, json={"query": {"search": [{"title": "Apollo 13"}]}}),
            httpx.Response(
                200,
                json={
                    "query": {
                        "pages": {
                            "1": {
                                "extract": (
                                    "Apollo 13 launched on April 11, 1970, toward the Moon. "
                                    "An oxygen tank exploded two days later, crippling the Service Module."
                                )
                            }
                        }
                    }
                },
            ),
        ]
    )
    respx.get("https://en.wikipedia.org/api/rest_v1/page/summary/Apollo_13").mock(
        return_value=httpx.Response(
            200,
            json={
                "title": "Apollo 13",
                "extract": "Apollo 13 was the seventh crewed mission in the Apollo program.",
                "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Apollo_13"}},
            },
        )
    )
    respx.get("https://commons.wikimedia.org/w/api.php").mock(
        return_value=httpx.Response(
            200,
            json={
                "query": {
                    "pages": {
                        "10": {
                            "title": "File:Apollo_13_ok.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1200,
                                    "height": 900,
                                    "thumburl": "https://upload.wikimedia.org/ok.jpg",
                                    "extmetadata": {"LicenseShortName": {"value": "Public domain"}},
                                }
                            ],
                        },
                        "11": {
                            "title": "File:Apollo_13_nc.jpg",
                            "imageinfo": [
                                {
                                    "mime": "image/jpeg",
                                    "width": 1200,
                                    "height": 900,
                                    "thumburl": "https://upload.wikimedia.org/nc.jpg",
                                    "extmetadata": {"LicenseShortName": {"value": "CC BY-NC 4.0"}},
                                }
                            ],
                        },
                    }
                }
            },
        )
    )
    respx.get("https://images-api.nasa.gov/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "collection": {
                    "items": [
                        {
                            "data": [{"title": "Apollo 13 Damaged Module"}],
                            "links": [{"render": "image", "href": "https://images-assets.nasa.gov/a13.jpg"}],
                        }
                    ]
                }
            },
        )
    )

    dossier = TopicResearcher().research("Apollo 13")
    assert dossier.canonical_title == "Apollo 13"
    assert len(dossier.facts) >= 2
    urls = {m.url for m in dossier.media_candidates}
    assert "https://upload.wikimedia.org/ok.jpg" in urls
    assert "https://images-assets.nasa.gov/a13.jpg" in urls
    assert "https://upload.wikimedia.org/nc.jpg" not in urls
