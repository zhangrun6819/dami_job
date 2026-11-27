import os
import sqlite3
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("DAMI_DB_PATH", ROOT / "jobs.sqlite3"))


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(connect()) as conn, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY,
                source TEXT NOT NULL,
                title TEXT NOT NULL COLLATE NOCASE,
                company TEXT NOT NULL COLLATE NOCASE,
                city TEXT NOT NULL COLLATE NOCASE,
                salary TEXT NOT NULL,
                jd TEXT NOT NULL,
                url TEXT NOT NULL,
                score INTEGER CHECK (score BETWEEN 0 AND 100),
                reason TEXT NOT NULL DEFAULT '',
                warning TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '待分类',
                applied INTEGER NOT NULL DEFAULT 0 CHECK (applied IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                UNIQUE(company, title, city)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS jobs_url ON jobs(url) WHERE url <> '';
        """)


def import_jobs(jobs):
    result = dict(added=0, updated=0, skipped=0)
    with closing(connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        for job in jobs:
            matches = conn.execute("""
                SELECT * FROM jobs WHERE (url <> '' AND url = :url)
                  OR (company = :company AND title = :title AND city = :city)
            """, job).fetchall()
            if not matches:
                conn.execute("""
                    INSERT INTO jobs (source, title, company, city, salary, jd, url, category)
                    VALUES (:source, :title, :company, :city, :salary, :jd, :url, :category)
                """, job)
                result["added"] += 1
                continue
            if len(matches) != 1:
                result["skipped"] += 1
                result["conflicts"] = result.get("conflicts", 0) + 1
                continue
            existing = matches[0]
            city = existing["city"]
            if not city and job["city"] and not conn.execute("""
                SELECT 1 FROM jobs WHERE company=? AND title=? AND city=?
            """, (existing["company"], existing["title"], job["city"])).fetchone():
                city = job["city"]
            jd = existing["jd"] or job["jd"]
            salary = existing["salary"] or job["salary"]
            url = existing["url"] or job["url"]
            category = existing["category"]
            if category == "待分类":
                category = job["category"]
            if (city, jd, salary, url, category) == tuple(existing[k] for k in ("city", "jd", "salary", "url", "category")):
                result["skipped"] += 1
                continue
            reset = (city, jd, salary) != (existing["city"], existing["jd"], existing["salary"])
            conn.execute("""
                UPDATE jobs SET city=?, jd=?, salary=?, url=?, category=?,
                  score=CASE WHEN ? THEN NULL ELSE score END,
                  reason=CASE WHEN ? THEN '' ELSE reason END,
                  warning=CASE WHEN ? THEN '' ELSE warning END
                WHERE id=?
            """, (city, jd, salary, url, category, reset, reset, reset, existing["id"]))
            result["updated"] += 1
    return result


def list_jobs(city=None, category=None, min_score=None, applied=None):
    with closing(connect()) as conn:
        jobs = conn.execute("""
            SELECT * FROM jobs
            WHERE (? IS NULL OR city=?) AND (? IS NULL OR category=?)
              AND (? IS NULL OR score>=?) AND (? IS NULL OR applied=?)
            ORDER BY score DESC NULLS LAST, id DESC
        """, (city, city, category, category, min_score, min_score, applied, applied))
        facets = {
            "cities": [r[0] for r in conn.execute("SELECT DISTINCT city FROM jobs ORDER BY city") if r[0]],
            "categories": [r[0] for r in conn.execute("SELECT DISTINCT category FROM jobs ORDER BY category")],
        }
        return {"jobs": [dict(row) for row in jobs], **facets}


def get_job(job_id):
    with closing(connect()) as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None


def unscored_jobs(limit):
    with closing(connect()) as conn:
        jobs = conn.execute("SELECT * FROM jobs WHERE score IS NULL ORDER BY id LIMIT ?", (limit,))
        return [dict(row) for row in jobs]


def save_scores(jobs, scores):
    with closing(connect()) as conn, conn:
        cursor = conn.executemany("""
            UPDATE jobs SET score=?, reason=?, warning=?, category=?
            WHERE id=? AND score IS NULL AND city=? AND jd=? AND salary=?
        """, [
            (score["score"], score["reason"], score["warning"], score["category"],
             job["id"], job["city"], job["jd"], job["salary"])
            for job, score in zip(jobs, scores, strict=True)
        ])
        return cursor.rowcount


def set_applied(job_id, applied):
    with closing(connect()) as conn, conn:
        return conn.execute("UPDATE jobs SET applied=? WHERE id=?", (applied, job_id)).rowcount > 0
