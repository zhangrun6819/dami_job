import argparse
import csv
import io
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app import db

PUBLIC_URL = "https://api.ashbyhq.com/posting-api/job-board/notion"
PUBLIC_SOURCE = "Notion 招聘（Ashby）"
CATEGORIES = ("AI 应用开发", "全栈", "产品经理", "AI 运营增长", "其他", "待分类")

# boss_jobs uses boss_name, boss_details uses company and jd.
FIELD_MAP = {
    "title": ("title", "jobName", "岗位名", "职位名称"),
    "company": ("company", "boss_name", "brandName", "公司"),
    "city": ("city", "cityName", "location", "城市", "地点"),
    "salary": ("salary", "salaryDesc", "薪资"),
    "jd": ("jd", "description", "职位描述"),
    "url": ("job_link", "link", "url", "原链接"),
    "source": ("source", "来源"),
    "category": ("category", "岗位类别"),
}
TITLE_CATEGORIES = {
    "产品经理": r"产品(经理|实习)|product manag",
    "AI 运营增长": r"运营|增长|\bgrowth\b",
    "全栈": r"全栈|full[\s-]?stack",
    "AI 应用开发": r"大模型|人工智能|机器学习|\b(ai|llm|machine learning|applied scientist)\b",
}


def classify(title):
    return next((label for label, pattern in TITLE_CATEGORIES.items()
                 if re.search(pattern, title, re.IGNORECASE)), "待分类")


def normalize(row, default_city="", default_source="BOSS直聘"):
    job = {}
    for field, aliases in FIELD_MAP.items():
        job[field] = next((row[key].strip() for key in aliases
                           if isinstance(row.get(key), str) and row[key].strip()), "")
    if not job["title"] or not job["company"]:
        raise ValueError("缺少岗位名或公司")
    city = (job["city"] or default_city).partition("·")[0].strip()
    job["city"] = city.removesuffix("市") if len(city) > 1 else city
    job["source"] = job["source"] or default_source
    if job["category"] not in CATEGORIES:
        job["category"] = classify(job["title"])
    if job["url"]:
        parsed = urlsplit(job["url"])
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or re.search(r"[\s\\\x00-\x1f\x7f]", job["url"])):
            raise ValueError("原链接必须是有效的 HTTP(S) URL")
    return job


def parse_export(content, extension):
    raw = content.decode("utf-8-sig")
    default_city = ""
    if extension == ".json":
        payload = json.loads(raw)
        if isinstance(payload, dict):
            default_city = payload.get("city")
            rows = payload.get("jobs")
        else:
            rows = payload
        if not isinstance(rows, list):
            raise ValueError("JSON 需要岗位数组或包含 jobs 数组的对象")
    elif extension == ".csv":
        reader = csv.DictReader(io.StringIO(raw, newline=""), strict=True)
        if not reader.fieldnames:
            raise ValueError("CSV 缺少表头")
        rows = list(reader)
    else:
        raise ValueError("仅支持 JSON 或 CSV 文件")
    default_city = default_city if isinstance(default_city, str) else ""
    jobs = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or None in row:
            raise ValueError(f"第 {index} 条岗位的字段格式无效")
        try:
            jobs.append(normalize(row, default_city))
        except ValueError as exc:
            raise ValueError(f"第 {index} 条岗位：{exc}") from exc
    return jobs


def fetch_public_jobs():
    response = httpx.get(
        PUBLIC_URL, params={"includeCompensation": "true"},
        headers={"Accept": "application/json", "User-Agent": "DamiJob/0.1"},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise ValueError("公开源响应中缺少 jobs 数组")
    jobs = []
    for posting in payload["jobs"]:
        if not isinstance(posting, dict):
            raise ValueError("公开源返回了无效的岗位记录")
        if posting.get("isListed") is not True or posting.get("employmentType") != "Intern":
            continue
        compensation = posting.get("compensation") or {}
        jobs.append(normalize({
            "title": posting.get("title"),
            "company": "Notion",
            "location": posting.get("location"),
            "salary": compensation.get("compensationTierSummary", "") if isinstance(compensation, dict) else "",
            "jd": posting.get("descriptionPlain"),
            "url": posting.get("applyUrl") or posting.get("jobUrl"),
        }, default_source=PUBLIC_SOURCE))
        if not jobs[-1]["url"] or not jobs[-1]["jd"]:
            raise ValueError("公开源实习岗位缺少 JD 或投递链接")
    return jobs


def main():
    parser = argparse.ArgumentParser(description="导入 BOSS 导出文件或 Notion 的公开实习岗位")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path)
    source.add_argument("--public", action="store_true")
    args = parser.parse_args()
    try:
        jobs = fetch_public_jobs() if args.public else parse_export(args.file.read_bytes(), args.file.suffix.lower())
    except (OSError, ValueError, csv.Error, httpx.HTTPError) as exc:
        parser.exit(1, f"导入失败：{exc}\n")
    db.init_db()
    print(json.dumps({"received": len(jobs), **db.import_jobs(jobs)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
