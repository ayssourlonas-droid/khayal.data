#!/usr/bin/env python3
"""يكتب التقييمات الخارجية داخل ملف كل عمل (main_scene) في data_games.json وdata_games_featured.json وdata_films.json.

الحقول التي يضيفها لكل عمل (من 10):
  ext_rating  = الشريط الأصفر : الأفلام → تقييم IMDb (عبر OMDb) ، الألعاب → تقييم مشتق من نجوم GitHub
  top_rating  = الشريط الأحمر : أعلى تقييم بلغه العمل في أي منصة مدعومة
                (الأفلام: الأعلى بين IMDb وRotten Tomatoes وMetacritic ، الألعاب: GitHub فقط حالياً فيساوي الأصفر)
  rating_src  = الأرقام الخام التي اشتُقّت منها (للمراجعة)
  rating_manual = true إن أدخل التقييم يدوياً من تطبيق المتحكم (فلا يستبدله السكربت)
  rating_at   = تاريخ آخر جلب (لا يُجلب العمل مجدداً قبل مرور 7 أيام، ما لم يُفرض FORCE=1)

تحويل نجوم GitHub إلى تقييم من 10 (لوغاريتمي، لأن النجوم تتضاعف ولا تتدرج):
  ext = min(10, 2.5 × log10(نجوم + 1))   →  100 نجمة = 5.0 ، 1,000 = 7.5 ، 10,000 = 10

يحتاج: GITHUB_TOKEN (يوفّره Actions تلقائياً) ، وOMDB_KEY (سر المستودع، مجاني من omdbapi.com) للأفلام.
بلا OMDB_KEY تُترك الأفلام كما هي. لا يغيّر أي حقل آخر في الملفات، ولا شكل التنسيق (مسافتان، عربي صريح).
"""
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.environ.get("DATA_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME_FILES = ["data_games.json", "data_games_featured.json"]
FILM_FILES = ["data_films.json"]
REFRESH_DAYS = 7
GH_RE = re.compile(r"github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?].*)?$", re.I)


def http_json(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "khayal-ratings", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def stars_to_score(stars):
    return round(min(10.0, 2.5 * math.log10(max(0, stars) + 1)), 1)


def github_stars(url, token):
    m = GH_RE.search(url or "")
    if not m:
        return None
    h = {"Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    try:
        return int(http_json(f"https://api.github.com/repos/{m.group(1)}/{m.group(2)}", h)["stargazers_count"])
    except urllib.error.HTTPError as e:
        print(f"  github {m.group(1)}/{m.group(2)}: HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        print(f"  github {m.group(1)}/{m.group(2)}: {e}")
    return None


def omdb(title, year, key):
    q = {"apikey": key, "t": title}
    if re.fullmatch(r"\d{4}", year or ""):
        q["y"] = year
    try:
        j = http_json("https://www.omdbapi.com/?" + urllib.parse.urlencode(q))
    except Exception as e:  # noqa: BLE001
        print(f"  omdb {title}: {e}")
        return None
    if j.get("Response") != "True":
        print(f"  omdb {title}: {j.get('Error')}")
        return None
    out = {}
    try:
        if j.get("imdbRating") not in (None, "N/A"):
            out["imdb"] = float(j["imdbRating"])
    except ValueError:
        pass
    for r in j.get("Ratings", []):
        v, src = str(r.get("Value", "")), r.get("Source", "")
        try:
            if src == "Rotten Tomatoes" and v.endswith("%"):
                out["rt"] = round(float(v[:-1]) / 10, 1)
            elif src == "Metacritic" and "/" in v:
                out["mc"] = round(float(v.split("/")[0]) / 10, 1)
        except ValueError:
            pass
    return out or None


def main():
    token, okey = os.environ.get("GITHUB_TOKEN", ""), os.environ.get("OMDB_KEY", "")
    force = os.environ.get("FORCE") == "1"
    now = datetime.now(timezone.utc)
    today, cut = now.strftime("%Y-%m-%d"), (now - timedelta(days=REFRESH_DAYS)).strftime("%Y-%m-%d")
    cache = {}          # نتيجة كل عمل داخل هذا التشغيل (الملفان الأولان قد يتشاركان الألعاب نفسها)
    stat = {"ok": 0, "fail": 0}

    def fetch(kind, rec):
        main_scene = rec.get("main_scene")
        if not isinstance(main_scene, dict):
            return None
        key = (kind, rec.get("id"))
        if key in cache:
            return cache[key]
        if main_scene.get("rating_manual"):   # أدخله صاحب المشروع يدوياً من المتحكم: لا يُستبدل
            cache[key] = None
            return None
        if not force and str(main_scene.get("rating_at", "")) >= cut and "ext_rating" in main_scene:
            cache[key] = None
            return None
        res = None
        if kind == "game":
            stars = github_stars((rec.get("details_scene") or {}).get("source_url", ""), token)
            if stars is not None:
                y = stars_to_score(stars)
                res = {"ext_rating": y, "top_rating": y, "rating_src": {"github_stars": stars}}
            time.sleep(0.2)
        elif okey:
            title = str(main_scene.get("title_en") or "").strip()
            if title:
                got = omdb(title, str(rec.get("release_year") or ""), okey)
                if got:
                    res = {"ext_rating": round(got.get("imdb", 0.0), 1), "top_rating": round(max(got.values()), 1),
                           "rating_src": got}
                time.sleep(0.3)
        if res:
            res["rating_at"] = today
            stat["ok"] += 1
        elif kind == "game" or okey:
            stat["fail"] += 1
        cache[key] = res
        return res

    changed = []
    for kind, files in (("game", GAME_FILES), ("film", FILM_FILES)):
        for name in files:
            path = os.path.join(ROOT, name)
            if not os.path.exists(path):
                continue
            raw = open(path, encoding="utf-8").read()
            try:
                data = json.loads(raw)
            except ValueError:
                print(f"{name}: JSON غير صالح، تخطّيته")
                continue
            if not isinstance(data, list):
                continue
            touched = False
            for rec in data:
                if not isinstance(rec, dict) or not isinstance(rec.get("id"), int):
                    continue
                res = fetch(kind, rec)
                if res:
                    rec["main_scene"].update(res)
                    touched = True
            if touched:
                out = json.dumps(data, ensure_ascii=False, indent=2)
                if raw.endswith("\n"):
                    out += "\n"
                if out != raw:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(out)
                    changed.append(name)
    print(f"{stat['ok']} عمل محدَّث، {stat['fail']} فشل. ملفات تغيّرت: {', '.join(changed) or 'لا شيء'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
