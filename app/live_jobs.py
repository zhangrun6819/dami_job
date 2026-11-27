import logging
from datetime import datetime, timezone
from threading import Lock
from time import monotonic

import httpx

from app.importer import normalize

TENCENT = "https://join.qq.com"
TARGET_CITIES = ("深圳", "广州", "杭州", "福州")
REFRESH_SECONDS = 900
RETRY_SECONDS = 60
logger = logging.getLogger(__name__)
refresh_lock = Lock()
snapshot = None
next_refresh = 0.0
refresh_failed = False


def fetch_tencent_jobs():
    jobs = {}
    with httpx.Client(timeout=8) as client:
        for keyword in ("Agent", "大模型", "AI"):
            payload = {
                "projectIdList": [], "projectMappingIdList": [104],
                "keyword": keyword, "bgList": [], "workCountryType": 0,
                "workCityList": ["1", "5", "7"], "recruitCityList": [],
                "positionFidList": [], "pageIndex": 1, "pageSize": 20,
            }
            result = client.post(TENCENT + "/api/v1/position/searchPosition", json=payload)
            result.raise_for_status()
            body = result.json()
            data = body.get("data") if isinstance(body, dict) and body.get("status") == 0 else None
            if not isinstance(data, dict) or not isinstance(data.get("positionList"), list):
                raise ValueError("腾讯官网的岗位列表格式已变化")
            for posting in data["positionList"]:
                post_id = posting.get("postId")
                if (posting.get("projectName") != "日常实习" or not isinstance(post_id, str)
                        or not post_id.isascii() or not post_id.isdecimal() or post_id in jobs
                        or not posting.get("positionTitle")):
                    continue
                cities = [city for city in TARGET_CITIES if city in (posting.get("workCities") or "")]
                if not cities:
                    continue
                jobs[post_id] = {
                    **normalize({
                        "title": posting["positionTitle"], "company": "腾讯", "city": cities[0],
                        "url": TENCENT + "/post_detail.html?postid=" + post_id,
                        "source": "腾讯招聘官网",
                    }),
                    "id": post_id, "cities": cities, "score": None, "reason": "", "warning": "", "applied": 0,
                }
    return list(jobs.values())


def list_live_jobs(city, category, min_score, applied):
    global snapshot, next_refresh, refresh_failed
    with refresh_lock:
        if monotonic() >= next_refresh:
            try:
                snapshot = (fetch_tencent_jobs(), datetime.now(timezone.utc).isoformat())
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("腾讯官网岗位刷新失败: %s", exc)
                refresh_failed = True
                next_refresh = monotonic() + RETRY_SECONDS
            else:
                refresh_failed = False
                next_refresh = monotonic() + REFRESH_SECONDS
        if snapshot is None:
            raise ValueError("暂时无法访问腾讯招聘官网，请稍后刷新。")
        rows, fetched_at = snapshot
        stale = refresh_failed
    jobs = [
        {**job, "city": city or job["city"]}
        for job in rows
        if (city is None or city in job["cities"]) and (category is None or job["category"] == category)
        and min_score is None and applied is not True
    ]
    return {
        "jobs": jobs, "cities": sorted({loc for job in rows for loc in job["cities"]}),
        "categories": sorted({job["category"] for job in rows}),
        "fetched_at": fetched_at, "stale": stale, "live": True,
    }
