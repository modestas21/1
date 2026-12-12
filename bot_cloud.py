import unicodedata
import os
import re
import html
import json
import time
import math
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import requests
import pandas as pd

IS_CLOUD = os.environ.get("GITHUB_ACTIONS") == "true"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = BASE_DIR if IS_CLOUD else (BASE_DIR if os.path.exists(BASE_DIR) else r"/root/bettingbot")

if IS_CLOUD:
    SITE_DIR = DATA_DIR
else:
    _cand_local = r"/root/svetaine"
    _cand_desk = r"/root/svetaine"
    if os.path.exists(os.path.join(_cand_local, ".git")):
        SITE_DIR = _cand_local
    elif os.path.exists(os.path.join(_cand_desk, ".git")):
        SITE_DIR = _cand_desk
    elif os.path.exists(_cand_local):
        SITE_DIR = _cand_local
    else:
        SITE_DIR = _cand_desk

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(SITE_DIR, exist_ok=True)
os.makedirs(os.path.join(DATA_DIR, "backup"), exist_ok=True)
if not IS_CLOUD:
    try:
        shutil.copyfile(__file__, os.path.join(DATA_DIR, "backup", "bot_last_good.py"))
    except Exception:
        pass

BANKROLL_FILE = os.path.join(DATA_DIR, "bot_bankroll.json")
HISTORY_FILE = os.path.join(DATA_DIR, "ai_atmintis.csv")
FD_CACHE_FILE = os.path.join(DATA_DIR, "fd_cache.json")
EUROLEAGUE_QUEUE_FILE = os.path.join(DATA_DIR, "euroleague_queue.json")
LOCAL_HTML = os.path.join(DATA_DIR, "geriausi_statymai.html")
SITE_HTML = os.path.join(SITE_DIR, "index.html")

SOFA_API = "https://api.sofascore.com/api/v1/sport/football"
SOFA_BASKETBALL_API = "https://api.sofascore.com/api/v1/sport/basketball"
EUROLEAGUE_API = "https://api.sofascore.com/api/v1/unique-tournament/138"
SPORTSMOLE_URL = "https://www.sportsmole.co.uk/football/"
SCORES365_API = (
    "https://webws.365scores.com/web/games/allscores/"
    "?appTypeId=5&langId=1&timezoneName=Europe/Vilnius&userCountryId=128&sports=1,2&showOdds=true"
)
SPORTSDB_API = "https://www.thesportsdb.com/api/v1/json/3/eventsday.php?s=Soccer&d="
OPENLIGA_API = "https://api.openligadb.de/getmatchdata/bl1"
FD_BASE_URL = "https://footballdata.io/api/v1"
FD_API_KEY = "fd_34724fd9f92beb12d984b92190e18c0fe52215897f41e60c"
ESPN_API = "https://site.api.espn.com/apis/site/v2/sports/soccer/all/scoreboard"

SESSION = requests.Session()
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.sofascore.com/",
    "Origin": "https://www.sofascore.com",
}
SESSION.headers.update({"User-Agent": HEADERS["User-Agent"]})
LT_TZ = ZoneInfo("Europe/Vilnius")
LOG_FILE = os.path.join(DATA_DIR, "bot_log.txt")

def log_err(msg):
    try:
        ts = datetime.now(LT_TZ).strftime("%Y-%m-%d %H:%M:%S")
        lines = []
        if os.path.exists(LOG_FILE):
            lines = open(LOG_FILE, encoding="utf-8").readlines()[-190:]
        lines.append(f"[{ts}] {msg}\n")
        open(LOG_FILE, "w", encoding="utf-8").writelines(lines)
    except Exception:
        pass

def safe_write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    if path == BANKROLL_FILE:
        try:
            shutil.copyfile(path, os.path.join(DATA_DIR, "backup", "bankroll_last_good.json"))
        except Exception:
            pass


LAST_GIT_PUSH = 0.0


def ensure_autostart():
    if IS_CLOUD or os.name != "nt":
        return
    try:
        import winreg

        bat = os.path.join(BASE_DIR, "PALEISTI_BOTA.bat")
        if not os.path.exists(bat):
            return
        cmd = f'cmd /c start "" "{bat}"'
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
        winreg.SetValueEx(key, "BettingBot", 0, winreg.REG_SZ, cmd)
        winreg.CloseKey(key)
    except Exception:
        pass


ensure_autostart()


def to_lt_dt(raw_dt, fallback_str):
    if not raw_dt:
        return fallback_str
    s = str(raw_dt).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(LT_TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return s[:16].replace("T", " ") if len(s) >= 16 else fallback_str


def match_key(dt_str, home, away):
    h_l, a_l = str(home).lower(), str(away).lower()
    age = "u19" if ("u19" in h_l or "u21" in h_l or "u23" in h_l) else "main"
    syn = {"psg": "paris", "saintgermain": "paris", "utd": "united", "munchen": "bayern", "munich": "bayern", "internazionale": "inter", "qpr": "queens", "mk": "milton", "bilbao": "athletic", "wolves": "wolverhampton"}
    def root(t):
        t_clean = "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")
        t_clean = re.sub(r"\(w\)|\bwomen\b", "", t_clean)
        toks = [syn.get(w, w) for w in norm_team(t_clean).split() if len(w) > 1 and w not in ("al", "el", "de", "la", "cd", "ud", "cf", "real", "vfb", "club", "aj", "nk", "kk", "bc")]
        return toks[0] if toks else ""
    return (str(dt_str)[:10], age, root(home), root(away))

def strip_tags(txt):
    return re.sub(r"<[^>]+>", "", str(txt)).strip()

def norm_team(name):
    name = strip_tags(name)
    s = re.sub(r"[^a-z0-9\s]", "", str(name).lower())
    drop = {"fc", "cf", "sc", "ac", "afc", "fk", "sk", "bk", "cd", "ud", "sd", "rc", "as", "ss", "us", "vfb", "sv", "tsg", "rb", "club", "sirjan", "baghdad"}
    parts = [p for p in s.split() if p not in drop]
    return " ".join(parts).strip() or s.strip()


def load_history_stats():
    if not os.path.exists(HISTORY_FILE):
        return {}, "AI Savianalize: Kaupiami nauji duomenys."
    try:
        df_m = pd.read_csv(HISTORY_FILE)
        bg = df_m[df_m["Statusas"].isin(["Laimeta", "Pralaimeta"])]
        if not bg.empty:
            v = len(bg)
            w = len(bg[bg["Statusas"] == "Laimeta"])
            kor = {}
            for lg, g in bg.groupby("Lyga"):
                if len(g) >= 2:
                    kor[lg] = max(-0.07, min(0.06, ((len(g[g["Statusas"] == "Laimeta"]) / len(g)) - 0.52) * 0.25))
            bad_leagues = set()
            for lg, g in bg.groupby("Lyga"):
                wr = len(g[g["Statusas"] == "Laimeta"]) / len(g)
                if len(g) >= 2 and wr < 0.35:
                    bad_leagues.add(str(lg))
            kor["__banned__"] = bad_leagues
            return kor, f"AI Savianalize: Patikrinta {v} macu. Tikslumas: {round((w / v) * 100, 1)}% ({w}/{v})"
    except Exception:
        pass
    return {}, "AI Savianalize: Kaupiami nauji duomenys."


def fetch_footballdata_io(today_str):
    now_ts = time.time()
    if os.path.exists(FD_CACHE_FILE):
        try:
            with open(FD_CACHE_FILE, encoding="utf-8") as f:
                c = json.load(f)
            if now_ts - float(c.get("ts", 0)) < 600 and c.get("date") == today_str:
                return c.get("matches", [])
        except Exception:
            pass
    matches = []
    seen_ids = set()
    hdr = {"Authorization": f"Bearer {FD_API_KEY}"}
    for ep in ("/fixtures/live", "/fixtures/today"):
        try:
            r = SESSION.get(f"{FD_BASE_URL}{ep}", headers=hdr, timeout=5).json()
            if r.get("success") and isinstance(r.get("data"), list):
                for m in r["data"]:
                    mid = m.get("match_id") or m.get("id")
                    if mid and mid in seen_ids:
                        continue
                    if mid:
                        seen_ids.add(mid)
                    matches.append(m)
        except Exception:
            pass
    if matches:
        try:
            with open(FD_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump({"ts": now_ts, "date": today_str, "matches": matches}, f)
        except Exception:
            pass
    return matches


def fetch_euroleague_week(today_str, week_offset=0):
    base_dt = datetime.now(LT_TZ) + timedelta(weeks=week_offset)
    target = base_dt.strftime("%Y-%m-%d")
    evs = []
    urls = [f"{EUROLEAGUE_API}/events/next/0", f"{EUROLEAGUE_API}/events/last/0"]
    for d_off in range(-2, 7):
        d_s = (base_dt + timedelta(days=d_off)).strftime("%Y-%m-%d")
        urls.append(f"{SOFA_BASKETBALL_API}/scheduled-events/{d_s}")
    for u in urls:
        try:
            evs.extend(SESSION.get(u, headers=HEADERS, timeout=4).json().get("events") or [])
        except Exception:
            pass
    return evs, target


def fetch_all_sources(today_str):
    sm_list, odds_map, games_365, sdb_list, ol_list, sofa_evs, basket_evs, espn_evs = [], {}, [], [], [], [], [], []
    print(" -> 1/5: SportsMole naujienos...")
    try:
        html_txt = SESSION.get(SPORTSMOLE_URL, timeout=5).text
        for t in re.findall(r'title="([^"]{15,140})"', html_txt):
            tl = t.lower()
            if any(w in tl for w in ("vs.", "vs ", "injury", "lineup", "prediction", "team news", "preview")):
                sm_list.append("[SportsMole] " + html.unescape(t.strip()))
    except Exception:
        pass

    print(" -> 2/5: 365Scores ir SofaScore koeficientai...")
    try:
        r365 = SESSION.get(SCORES365_API, timeout=6).json()
        games_365 = r365.get("games", []) or []
        for g in games_365:
            hc = g.get("homeCompetitor", {}).get("name", "").lower().strip()
            ac = g.get("awayCompetitor", {}).get("name", "").lower().strip()
            odds_obj = g.get("odds") or g.get("mainOdds") or {}
            opts = odds_obj.get("options") or []
            if not opts and isinstance(odds_obj.get("lines"), list) and odds_obj["lines"]:
                opts = odds_obj["lines"][0].get("options", [])
            if hc and ac and len(opts) >= 3:
                try:
                    o1 = float(opts[0].get("rate", 0))
                    ox = float(opts[1].get("rate", 0))
                    o2 = float(opts[2].get("rate", 0))
                    if o1 > 1.01 and o2 > 1.01:
                        odds_map.setdefault(f"{hc}__{ac}", []).append((o1, ox, o2, "365Scores"))
                except Exception:
                    pass
    except Exception:
        pass

    for u_odds in (
        f"{SOFA_API}/odds/1/featured/{today_str}",
        f"https://api.sofascore.com/api/v1/odds/1/featured/{today_str}",
        f"https://api.sofascore.com/api/v1/odds/2/featured/{today_str}",
        f"{SOFA_BASKETBALL_API}/odds/2/featured/{today_str}",
    ):
        try:
            r = SESSION.get(u_odds, headers=HEADERS, timeout=4).json()
            ev_map = {str(e.get("id")): e for e in (r.get("events") or [])}
            for eid_s, mdata in (r.get("featured") or {}).items():
                ev = ev_map.get(str(eid_s), {})
                hc = ev.get("homeTeam", {}).get("name", "").lower().strip()
                ac = ev.get("awayTeam", {}).get("name", "").lower().strip()
                ch = mdata.get("default", {}).get("choices", []) if isinstance(mdata.get("default"), dict) else []
                if hc and ac and len(ch) >= 3:
                    def fd(fr):
                        a, b = map(float, str(fr).split("/"))
                        return round(1.0 + (a / b), 2)
                    o1 = fd(ch[0].get("fractionalValue", "1/1"))
                    ox = fd(ch[1].get("fractionalValue", "2/1"))
                    o2 = fd(ch[2].get("fractionalValue", "2/1"))
                    if o1 > 1.01 and o2 > 1.01:
                        odds_map.setdefault(f"{hc}__{ac}", []).append((o1, ox, o2, "Bet365/SofaScore"))
            if ev_map:
                break
        except Exception:
            pass

    for u_ev in (f"{SOFA_API}/events/live", f"{SOFA_API}/scheduled-events/{today_str}", f"{SOFA_API}/events/finished/{today_str}"):
        try:
            evs = SESSION.get(u_ev, headers=HEADERS, timeout=4).json().get("events") or []
            sofa_evs.extend(evs)
        except Exception:
            pass

    for u_ev in (f"{SOFA_BASKETBALL_API}/events/live", f"{SOFA_BASKETBALL_API}/scheduled-events/{today_str}"):
        try:
            evs = SESSION.get(u_ev, headers=HEADERS, timeout=4).json().get("events") or []
            basket_evs.extend(evs)
        except Exception:
            pass

    print(" -> 3/5: TheSportsDB ir OpenLigaDB...")
    try:
        rs = SESSION.get(SPORTSDB_API + today_str, timeout=5).json()
        sdb_list = [e for e in (rs.get("events") or []) if e.get("strHomeTeam") and e.get("strAwayTeam")]
    except Exception:
        pass
    try:
        rol = SESSION.get(OPENLIGA_API, timeout=4).json()
        if isinstance(rol, list):
            ol_list = rol
    except Exception:
        pass

    print(" -> 4/5: ESPN Scoreboard & koeficientai...")
    try:
        espn_date = today_str.replace("-", "")
        re_data = SESSION.get(f"{ESPN_API}?dates={espn_date}&limit=300", timeout=5).json()
        espn_evs = re_data.get("events", []) or []
        for ev in espn_evs:
            comp = (ev.get("competitions") or [{}])[0]
            tms = comp.get("competitors", [])
            if len(tms) < 2:
                continue
            hm = next((t for t in tms if t.get("homeAway") == "home"), tms[0])
            aw = next((t for t in tms if t.get("homeAway") == "away"), tms[1])
            hn = hm.get("team", {}).get("displayName", "").lower().strip()
            an = aw.get("team", {}).get("displayName", "").lower().strip()
            odds_arr = comp.get("odds") or []
            if hn and an and odds_arr:
                ml = odds_arr[0].get("moneyline") or {}
                try:
                    def us_to_dec(val):
                        v = float(str(val).replace("+", ""))
                        return round(1 + v / 100, 2) if v > 0 else round(1 + 100 / abs(v), 2)
                    h_ml = ml.get("home", {}).get("close", {}).get("odds") or ml.get("home", {}).get("open", {}).get("odds")
                    d_ml = ml.get("draw", {}).get("close", {}).get("odds") or ml.get("draw", {}).get("open", {}).get("odds")
                    a_ml = ml.get("away", {}).get("close", {}).get("odds") or ml.get("away", {}).get("open", {}).get("odds")
                    if h_ml and a_ml:
                        o1 = us_to_dec(h_ml)
                        ox = us_to_dec(d_ml) if d_ml else 3.30
                        o2 = us_to_dec(a_ml)
                        if o1 > 1.01 and o2 > 1.01:
                            odds_map.setdefault(f"{hn}__{an}", []).append((o1, ox, o2, "ESPN/DraftKings"))
                except Exception:
                    pass
    except Exception:
        pass

    print(" -> 5/5: Analizuojami macai...")
    return list(dict.fromkeys(sm_list)), odds_map, games_365, sdb_list, ol_list, sofa_evs, basket_evs, espn_evs


def get_best_odds(home, away, omap):
    hk, ak = home.lower().strip(), away.lower().strip()
    pas = list(omap.get(f"{hk}__{ak}", []))
    if not pas:
        nh, na = norm_team(home), norm_team(away)
        hr = nh.split()[-1] if nh and len(nh.split()[-1]) > 3 else nh
        ar = na.split()[-1] if na and len(na.split()[-1]) > 3 else na
        if hr and ar:
            for k, v in omap.items():
                if hr in k and ar in k:
                    pas.extend(v)
                    break
    if not pas:
        return 0.0, 0.0, 0.0, "AI Stat Model"
    b1 = max(pas, key=lambda x: x[0])
    bx = max(pas, key=lambda x: x[1])
    b2 = max(pas, key=lambda x: x[2])
    return b1[0], bx[1], b2[2], " vs ".join(list(dict.fromkeys([x[3] for x in pas])))


def detect_sport(league, sport_hint="Football"):
    if sport_hint == "Basketball":
        return "Basketball"
    lg = str(league).lower()
    b_kw = ("nba", "ncaa", "eurocup", "eurolyg", "euroleague", "acb", "cba", "lnb", "nbb", "bnxt", "aba league", "korisliiga", "ligan", "liga otp", "liga uruguaya", "liga nacional", "liga argentina", "fiba", "basket", "kbl", "korean basketball", "tercera de ascenso", "pro a", "blno", "kup kre", "vtb", "lithuanian cup", "liga femenina", "g league", "fbu", "nb i", "1a feb", "1ª feb", "slb", "b. league", "b league", "superleague")
    return "Basketball" if any(k in lg for k in b_kw) else "Football"

def analyze_match(home, away, league, status, hs, as_, clock, dt_lt, sm_list, omap, kor_map, sport="Football"):
    sport = detect_sport(league, sport)
    o1, ox, o2, bk_src = get_best_odds(home, away, omap)
    if o1 > 1.01 and o2 > 1.01:
        ih, idr, ia = 1.0 / o1, 1.0 / max(1.5, ox), 1.0 / o2
        it = ih + idr + ia
        p_home, p_draw, p_away = ih / it, idr / it, ia / it
        xg_h = round(max(0.75, min(1.95, 1.38 * (p_home / max(0.20, p_away)) ** 0.28)), 2)
        xg_a = round(max(0.65, min(1.80, 1.15 * (p_away / max(0.20, p_home)) ** 0.28)), 2)
    else:
        h_seed = sum(ord(c) for c in home) % 35
        a_seed = sum(ord(c) for c in away) % 35
        xg_h = round(0.95 + (h_seed / 22.0), 2)
        xg_a = round(0.85 + (a_seed / 22.0), 2)
        diff = (xg_h - xg_a) * 0.22
        p_home = max(0.20, min(0.68, 0.40 + diff))
        p_away = max(0.18, min(0.65, 0.34 - diff))
        p_draw = max(0.18, 1.0 - p_home - p_away)

    kof_h = o1 if o1 > 1.01 else round(0.94 / p_home, 2)
    kof_d = ox if ox > 1.01 else round(0.94 / p_draw, 2)
    kof_a = o2 if o2 > 1.01 else round(0.94 / p_away, 2)

    p_u25 = sum(
        ((math.exp(-xg_h) * (xg_h ** h)) / math.factorial(h))
        * ((math.exp(-xg_a) * (xg_a ** a)) / math.factorial(a))
        for h in range(6) for a in range(6) if h + a <= 2
    )
    ou_pct = round(max(12.0, min(88.0, (1.0 - p_u25) * 100)), 1)
    ou_txt = f"OVER 2.5 ({ou_pct}%)" if ou_pct >= 50.0 else f"UNDER 2.5 ({round(100 - ou_pct, 1)}%)"
    btts_pct = round(max(26.0, min(62.5, (1.0 - math.exp(-xg_h)) * (1.0 - math.exp(-xg_a)) * 100)), 1)
    btts_txt = f"TAIP ({btts_pct}%)" if btts_pct >= 50.0 else f"NE ({round(100 - btts_pct, 1)}%)"

    kand = [
        ("1", f"1 - {home}", p_home, kof_h),
        ("X", "X - Lygiosios", p_draw, kof_d),
        ("2", f"2 - {away}", p_away, kof_a),
    ]
    kodas, pav, sansas, kof = max(kand, key=lambda x: x[2])
    sansas = max(0.18, min(0.92, sansas + kor_map.get(league, 0.0)))

    if 0.42 <= sansas < 0.54 and kodas in ("1", "2"):
        dc = min(0.88, sansas + p_draw)
        if dc >= 0.68:
            pav = f"1X - {home} arba Lyg. (Saugus)" if kodas == "1" else f"X2 - {away} arba Lyg. (Saugus)"
            sansas = dc
            kof = round(1.0 / ((1.0 / kof) + (1.0 / kof_d)), 2)

    if sport == "Basketball":
        pts_h = int(round(76 + (p_home * 16) + ((sum(ord(c) for c in home) % 7) - 3)))
        pts_a = int(round(74 + (p_away * 16) + ((sum(ord(c) for c in away) % 7) - 3)))
        if pts_h == pts_a:
            pts_h += 2
        tot_line = round((pts_h + pts_a) - 1.5, 1)
        ou_b_pct = round(min(84.0, max(56.0, 61.0 + abs(pts_h - pts_a) * 1.1)), 1)
        is_over_b = (pts_h + pts_a) >= 164
        ou_txt = f"OVER {tot_line} ({ou_b_pct}%)" if is_over_b else f"UNDER {tot_line + 3.0} ({ou_b_pct}%)"
        btts_txt = f"Fora: {home[:16].strip()} -4.5" if pts_h > pts_a else f"Fora: {away[:16].strip()} -3.5"
        kand_b = [("1", f"1 - {home}", p_home / (p_home + p_away), kof_h), ("2", f"2 - {away}", p_away / (p_home + p_away), kof_a)]
        kodas, pav, sansas, kof = max(kand_b, key=lambda x: x[2])
        sansas = max(0.35, min(0.89, sansas + kor_map.get(league, 0.0)))
        if ou_b_pct >= 72.0 and (ou_b_pct / 100.0) > sansas:
            pav = ou_txt
            sansas = ou_b_pct / 100.0
            kof = round(0.94 / sansas, 2)
    best_ou_p = 0.0 if sport == "Basketball" else (ou_pct if ou_pct >= 50.0 else (100.0 - ou_pct)) / 100.0
    if best_ou_p >= 0.63 and best_ou_p > sansas:
        pav = ou_txt
        sansas = best_ou_p
        kof = round(0.94 / sansas, 2)
    elif (btts_pct / 100.0) >= 0.65 and (btts_pct / 100.0) > sansas:
        pav = btts_txt if sport == "Basketball" else f"BTTS: {btts_txt}"
        sansas = btts_pct / 100.0
        kof = round(0.94 / sansas, 2)
    elif ((100.0 - btts_pct) / 100.0) >= 0.68 and ((100.0 - btts_pct) / 100.0) > sansas:
        pav = btts_txt if sport == "Basketball" else f"BTTS: {btts_txt}"
        sansas = (100.0 - btts_pct) / 100.0
        kof = round(0.94 / sansas, 2)

    if sport == "Basketball":
        ph_b = int(round(77 + (p_home * 15) + ((sum(ord(c) for c in home) % 7) - 3)))
        pa_b = int(round(75 + (p_away * 15) + ((sum(ord(c) for c in away) % 7) - 3)))
        if ph_b == pa_b:
            ph_b += 2
        tot_b = round((ph_b + pa_b) - 1.5, 1)
        ou_b_p = round(min(84.0, max(58.0, 62.0 + abs(ph_b - pa_b) * 1.1)), 1)
        ou_txt = f"OVER {tot_b} ({ou_b_p}%)" if (ph_b + pa_b) >= 164 else f"UNDER {tot_b + 3.0} ({ou_b_p}%)"
        btts_txt = f"Fora: {home[:16].strip()} -4.5" if ph_b > pa_b else f"Fora: {away[:16].strip()} -3.5"
        xg_h, xg_a = ph_b, pa_b
        if ou_b_p >= 73.0 and (ou_b_p / 100.0) > sansas:
            pav = ou_txt
            sansas = ou_b_p / 100.0
            kof = round(0.94 / sansas, 2)
    if sport != "Basketball":
        xg_h = round(max(0.85, min(1.85, float(xg_h) * 0.78)), 2)
        xg_a = round(max(0.75, min(1.75, float(xg_a) * 0.76)), 2)
        lam = xg_h + xg_a
        p_u25 = math.exp(-lam) * (1.0 + lam + (lam ** 2) / 2.0)
        ou_pct = round(max(36.0, min(61.5, (1.0 - p_u25) * 100)), 1)
        ou_txt = f"OVER 2.5 ({ou_pct}%)" if ou_pct >= 50.0 else f"UNDER 2.5 ({round(100.0 - ou_pct, 1)}%)"
        if "OVER 2.5" in pav or "UNDER 2.5" in pav or "BTTS:" in pav:
            sansas = max(0.51, min(0.615, sansas * 0.84))
            pav = ou_txt if ("OVER 2.5" in pav or "UNDER 2.5" in pav) else pav
            if "AI Stat Model" in bk_src:
                kof = round(0.94 / sansas, 2)
    if any(k in str(league).lower() for k in ("ncaaw", "u19", "u21", "u23", "youth", "reserve", "friendly")) and kodas == "2":
        sansas = min(sansas, 0.48)
        pav = f"X2 - {away} arba Lyg. (Saugus)" if sport != "Basketball" else f"2 - {away}"
    val_pct = round(((sansas * kof) - 1.0) * 100, 1)
    pas_txt = f"+{val_pct}% ({bk_src})" if val_pct > 2.0 else f"{val_pct:+.1f}% ({bk_src})"
    rizika = "GREEN (Easy)" if (sansas >= 0.54 and kof <= 1.95) else ("YELLOW (Mid)" if sansas >= 0.41 else "RED (Risky)")

    nr = home.split()[-1].lower() if len(home.split()[-1]) > 3 else home.lower()
    sr = away.split()[-1].lower() if len(away.split()[-1]) > 3 else away.lower()
    sm_info = next((t[:80] for t in sm_list if nr in t.lower() or sr in t.lower()), "-")

    if status == "post":
        tk = "1" if hs > as_ else ("2" if as_ > hs else "X")
        w_chk = evaluate_bet_win(pav, hs, as_)
        if w_chk == "PUSH":
            rez_txt = f"{hs}:{as_} (\u21a9\ufe0f)"
        elif w_chk is not None:
            rez_txt = f"{hs}:{as_} ({'\u2705' if w_chk else '\u274c'})"
        else:
            won = (kodas == tk) or ("1X" in pav and tk in ("1", "X")) or ("X2" in pav and tk in ("2", "X"))
            rez_txt = f"{hs}:{as_} ({'\u2705' if won else '\u274c'})"
    elif status == "in":
        rez_txt = f"\U0001F534 LIVE ({clock}) [{hs}:{as_}]"
        if hs > as_:
            sansas = min(0.92, max(sansas, 0.72 if hs - as_ >= 2 else 0.62))
            kof = round(max(1.08, 0.94 / sansas), 2)
            pav = f"1 - {home} (LIVE {hs}:{as_})"
        elif as_ > hs:
            sansas = min(0.92, max(sansas, 0.72 if as_ - hs >= 2 else 0.62))
            kof = round(max(1.08, 0.94 / sansas), 2)
            pav = f"2 - {away} (LIVE {hs}:{as_})"
    else:
        rez_txt = "Dar ne\u012fvyko"

    # Galutinis visos eilutes, datos ir koeficientu tikslumo patikrinimas
    try:
        dt_obj = datetime.strptime(str(dt_lt)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=LT_TZ)
        if status == "pre" and (datetime.now(LT_TZ) - dt_obj).total_seconds() > 7200:
            rez_txt = "Baigta"
    except Exception:
        pass
    kof = round(max(1.36, min(9.50, float(kof))), 2)
    sansas = round(max(0.14, min(0.76, float(sansas))), 4)
    val_pct = round(((sansas * kof) - 1.0) * 100, 1)
    if "AI Stat Model" in bk_src:
        bk_src = f"{'+' if val_pct > 0 else ''}{val_pct}% (AI Stat Model)"

    return {
        "Data (LT)": dt_lt,
        "Sportas": ("🏀 Krepšinis" if sport == "Basketball" else "⚽ Futbolas"),
        "Rizika": rizika,
        "Lyga": league or "World Football",
        "Rungtynes": (f"\U0001F534 LIVE | {home} vs {away}" if status == "in" else f"{home} vs {away}"),
        "Statymas": pav,
        "Koeficientas": f"{kof:.2f}",
        "Geriausia Pasiula": pas_txt,
        "Tikimybe_%": f"{sansas * 100:.1f}",
        "BTTS": btts_txt,
        "Over/Under 2.5": ou_txt,
        "xG (Ivarciai)": f"{xg_h} : {xg_a}",
        "Naujienos": sm_info,
        "Rezultatas": rez_txt,
        "_has_odds": o1 > 1.01 and o2 > 1.01,
        "_status": status,
        "_home": home,
        "_away": away,
        "_sport": sport,
    }


def evaluate_bet_win(pk, hg, ag):
    if "DNB 1" in pk:
        return "PUSH" if hg == ag else (hg > ag)
    if "DNB 2" in pk:
        return "PUSH" if hg == ag else (ag > hg)
    if "Fora:" in pk:
        if "-4.5" in pk:
            return (hg - 4.5) > ag
        if "-3.5" in pk:
            return (ag - 3.5) > hg
    m_ov = re.search(r"OVER\s+([0-9]+(?:\.[0-9]+)?)", pk)
    if m_ov:
        return (hg + ag) > float(m_ov.group(1))
    m_un = re.search(r"UNDER\s+([0-9]+(?:\.[0-9]+)?)", pk)
    if m_un:
        return (hg + ag) < float(m_un.group(1))
    if "BTTS: TAIP" in pk:
        return hg > 0 and ag > 0
    if "BTTS: NE" in pk:
        return hg == 0 or ag == 0
    if "1X" in pk:
        return hg >= ag
    if "X2" in pk:
        return ag >= hg
    if "X -" in pk:
        return hg == ag
    if "1 -" in pk:
        return hg > ag
    if "2 -" in pk:
        return ag > hg
    return None


def is_within_12h(dt_str):
    try:
        dt_m = datetime.strptime(str(dt_str)[:16], "%Y-%m-%d %H:%M").replace(tzinfo=LT_TZ)
        diff = (dt_m - datetime.now(LT_TZ)).total_seconds()
        return -7200 <= diff <= 43200
    except Exception:
        return True

ODDS_HIST_FILE = os.path.join(DATA_DIR, "odds_history.json")

def update_smart_money(df_all):
    oh = {}
    if os.path.exists(ODDS_HIST_FILE):
        try:
            oh = json.load(open(ODDS_HIST_FILE, encoding="utf-8"))
        except Exception:
            oh = {}
    sm_drops = {}
    for _, r in df_all.iterrows():
        if not bool(r.get("_has_odds", False)):
            continue
        k = "_".join(match_key(r["Data (LT)"], r["_home"], r["_away"]))
        cur_o = float(r["Koeficientas"] or 0)
        if cur_o <= 1.01:
            continue
        if k not in oh:
            oh[k] = {"open": cur_o, "ts": time.time()}
        else:
            op = float(oh[k].get("open", cur_o))
            if op > cur_o and ((op - cur_o) / op) >= 0.08:
                sm_drops[k] = round(((op - cur_o) / op) * 100, 1)
    # Isvalome senesnius nei 48 val. irasus
    now_t = time.time()
    oh = {k: v for k, v in oh.items() if now_t - float(v.get("ts", now_t)) < 172800}
    safe_write_json(ODDS_HIST_FILE, oh)
    return sm_drops

def get_pick_type_multipliers():
    mults = {"OVER": 1.0, "DNB": 1.0, "DC": 1.0, "HOME": 1.0, "AWAY": 1.0}
    if not os.path.exists(HISTORY_FILE):
        return mults
    try:
        dfh = pd.read_csv(HISTORY_FILE)
        bg = dfh[dfh["Statusas"].isin(["Laimeta", "Pralaimeta"])]
        buckets = {"OVER": [], "DNB": [], "DC": [], "HOME": [], "AWAY": []}
        for _, r in bg.iterrows():
            sp = str(r.get("Spejimas_Kodas", ""))
            won = 1 if r.get("Statusas") == "Laimeta" else 0
            if "OVER" in sp or "UNDER" in sp: buckets["OVER"].append(won)
            elif "DNB" in sp: buckets["DNB"].append(won)
            elif "1X" in sp or "X2" in sp: buckets["DC"].append(won)
            elif ": 1 -" in sp: buckets["HOME"].append(won)
            elif ": 2 -" in sp: buckets["AWAY"].append(won)
        for k, arr in buckets.items():
            if len(arr) >= 3:
                wr = sum(arr) / len(arr)
                mults[k] = 1.25 if wr >= 0.65 else (0.60 if wr < 0.52 else 1.0)
    except Exception:
        pass
    return mults

def get_streak_and_hot_leagues():
    mult = 1.0
    badge = ""
    hot_lgs = set()
    if not os.path.exists(HISTORY_FILE):
        return mult, badge, hot_lgs
    try:
        dfh = pd.read_csv(HISTORY_FILE)
        bg = dfh[dfh["Statusas"].isin(["Laimeta", "Pralaimeta"])]
        if not bg.empty:
            last5 = list(bg["Statusas"].head(5))
            w_run = 0
            for x in last5:
                if x == "Laimeta": w_run += 1
                else: break
            l_run = 0
            for x in last5:
                if x == "Pralaimeta": l_run += 1
                else: break
            if w_run >= 3:
                mult = 1.20
                badge = f"<span style='background:#064e3b;color:#4ade80;padding:3px 8px;border-radius:6px;font-size:11.5px;border:1px solid #059669'>&#128293; HOT STREAK ({w_run}W) +20%</span>"
            elif l_run >= 3:
                mult = 0.50
                badge = f"<span style='background:#1e293b;color:#38bdf8;padding:3px 8px;border-radius:6px;font-size:11.5px;border:1px solid #0284c7'>&#10052;&#65039; COOL-DOWN ({l_run}L) 50%</span>"
            for lg, g in bg.groupby("Lyga"):
                if len(g) >= 2 and (len(g[g["Statusas"] == "Laimeta"]) / len(g)) >= 0.70:
                    hot_lgs.add(str(lg))
    except Exception:
        pass
    return mult, badge, hot_lgs

def learn_from_mistakes():
    bad_teams = set()
    weak_patterns = set()
    if not os.path.exists(HISTORY_FILE):
        return bad_teams, weak_patterns
    try:
        dfh = pd.read_csv(HISTORY_FILE)
        bg = dfh[dfh["Statusas"].isin(["Laimeta", "Pralaimeta"])]
        if bg.empty:
            return bad_teams, weak_patterns
        # 1) Komandos, kurios jau >=2 kartus pralose musu statyma -> i juodaji sarasa!
        team_losses = {}
        for _, r in bg[bg["Statusas"] == "Pralaimeta"].iterrows():
            m_str = strip_tags(str(r.get("Rungtynes", ""))).split("|")[-1].strip()
            for tm in m_str.split(" vs "):
                tn = norm_team(tm)
                if len(tn) > 2:
                    team_losses[tn] = team_losses.get(tn, 0) + 1
        for tn, cnt in team_losses.items():
            if cnt >= 2:
                bad_teams.add(tn)
        # 2) Statymo tipai su < 48% sekmes istorijoje (bent 4 statymai) -> silpnas sablonas
        pat_stats = {k: list((0, 0)) for k in ("OVER", "UNDER", "AWAY", "HOME", "DC")}
        for _, r in bg.iterrows():
            sp = str(r.get("Spejimas_Kodas", ""))
            idx_w = 0 if r.get("Statusas") == "Laimeta" else 1
            if "OVER" in sp: pat_stats["OVER"][idx_w] += 1
            elif "UNDER" in sp: pat_stats["UNDER"][idx_w] += 1
            elif "1X" in sp or "X2" in sp: pat_stats["DC"][idx_w] += 1
            elif ": 2 -" in sp: pat_stats["AWAY"][idx_w] += 1
            elif ": 1 -" in sp: pat_stats["HOME"][idx_w] += 1
        for k, (w_c, l_c) in pat_stats.items():
            if (w_c + l_c) >= 4 and (w_c / (w_c + l_c)) < 0.48:
                weak_patterns.add(k)
    except Exception:
        pass
    return bad_teams, weak_patterns

import math

def poisson_over25_prob(exp_total_goals):
    lam = max(0.8, min(4.8, float(exp_total_goals)))
    p0 = math.exp(-lam)
    p1 = lam * math.exp(-lam)
    p2 = (lam ** 2 / 2.0) * math.exp(-lam)
    return round((1.0 - (p0 + p1 + p2)) * 100.0, 1)

def sharpe_value_score(prob_pct, odd):
    pr = max(0.05, min(0.95, prob_pct / 100.0))
    od = max(1.05, float(odd))
    ev = (pr * od) - 1.0
    var = pr * ((od - 1.0) ** 2) + (1.0 - pr)
    std = math.sqrt(max(0.05, var))
    return round(ev / std, 4)

def calculate_consensus_score(r, sm_drops, hot_lgs, pt_mults, sm_list):
    score = 0
    reasons = []
    pm = float(r.get("Tikimybe_%", 0) or 0)
    km = float(r.get("Koeficientas", 1.5) or 1.5)
    bk = str(r.get("Geriausia Pasiula", ""))
    lg = str(r.get("Lyga", ""))
    st_p = str(r.get("Statymas", ""))
    ilv = "LIVE" in str(r.get("Rezultatas", ""))

    # 1) Keli nepriklausomi saltiniai arba Smart Money kritimas (iki 30 balu)
    if " vs " in bk:
        score += 30
        reasons.append("2+ bukmekeriai")
    elif bool(r.get("_has_odds", False)):
        score += 18
    _mk_s = "_".join(match_key(r["Data (LT)"], r["_home"], r["_away"]))
    if sm_drops.get(_mk_s, 0.0) >= 8.0:
        score += 12
        reasons.append(f"Smart Money -{sm_drops[_mk_s]}%")

    # 2) Tikimybes ir vertes balansas (iki 30 balu)
    if pm >= 68.0:
        score += 24
        reasons.append(f"Tikimybe {pm:.0f}%")
    elif pm >= 60.0:
        score += 16
    if ((pm / 100.0) * km) >= 1.02:
        score += 10
        reasons.append("+EV verte")

    # 3) Istorinis lygos ir statymo tipo patikimumas (iki 25 balu)
    if lg in hot_lgs:
        score += 15
        reasons.append("HOT lyga")
    _m_cat = "OVER" if ("OVER" in st_p or "UNDER" in st_p) else ("DNB" if "DNB" in st_p else ("DC" if ("1X" in st_p or "X2" in st_p) else ("HOME" if "1 -" in st_p else "AWAY")))
    if pt_mults.get(_m_cat, 1.0) >= 1.15:
        score += 12
        reasons.append("Pelningas tipas")

    # 4) Draudimo (1X / X2 / DNB) arba gyvo pranašumo bonusas (iki 15 balu)
    if "1X -" in st_p or "X2 -" in st_p or "DNB " in st_p:
        score += 12
        reasons.append("Apdraustas 1X/DNB")
    if ilv and pm >= 72.0:
        score += 12
        reasons.append("Tvirtas LIVE")

    # Bauda uz jaunimo/draugiskas lygas arba traumu naujienas
    if any(k in lg.lower() for k in ("u19", "u21", "u23", "youth", "reserve", "friendly", "ncaaw")):
        score -= 18
    if "injury" in str(r.get("Naujienos", "")).lower():
        score -= 10

    return min(100, max(0, score)), " + ".join(reasons[:3])

def check_live_red_cards():
    rc_map = {}
    try:
        r = requests.get("https://sofascore.com", headers=HEADERS, timeout=6)
        if r.status_code == 200:
            for ev in r.json().get("events", []):
                h_rc = int((ev.get("homeScore") or {}).get("redCards", 0) or 0)
                a_rc = int((ev.get("awayScore") or {}).get("redCards", 0) or 0)
                if h_rc > 0 or a_rc > 0:
                    mk = match_key(datetime.now(LT_TZ).strftime("%Y-%m-%d"), ev["homeTeam"]["name"], ev["awayTeam"]["name"])
                    rc_map[mk] = (h_rc, a_rc)
    except Exception:
        pass
    return rc_map

LOG_FILE = "/root/bettingbot/bot_events.log"

def log_bot_event(msg):
    try:
        ts = datetime.now(LT_TZ).strftime("%H:%M:%S")
        lines = []
        if os.path.exists(LOG_FILE):
            lines = open(LOG_FILE, encoding="utf-8").read().splitlines()[-35:]
        lines.append(f"[{ts}] {msg}")
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        pass

def build_ai_brain_box():
    bad_tms, weak_pats = learn_from_mistakes()
    _, _, hot_lgs = get_streak_and_hot_leagues()
    banned_lgs = []
    if os.path.exists(HISTORY_FILE):
        try:
            hdf = pd.read_csv(HISTORY_FILE)
            bg = hdf[hdf["Statusas"].isin(["Laimeta", "Pralaimeta"])]
            for lg, g in bg.groupby("Lyga"):
                if len(g) >= 2 and (len(g[g["Statusas"] == "Laimeta"]) / len(g)) < 0.55:
                    banned_lgs.append(str(lg))
        except Exception:
            pass
    logs_txt = "Sistema veikia sklandziai — klaidu neuzfiksuota."
    if os.path.exists(LOG_FILE):
        try:
            raw_l = open(LOG_FILE, encoding="utf-8").read().splitlines()[-12:]
            if raw_l:
                logs_txt = "<br>".join(html.escape(x) for x in reversed(raw_l))
        except Exception:
            pass
    b_lgs_str = ", ".join(html.escape(x) for x in banned_lgs[:12]) if banned_lgs else "Nėra"
    b_tms_str = ", ".join(html.escape(x.title()) for x in sorted(bad_tms)[:15]) if bad_tms else "Nėra"
    h_lgs_str = ", ".join(html.escape(x) for x in sorted(hot_lgs)[:10]) if hot_lgs else "Kaupiami duomenys"
    return (
        f"<details style='background:#0f172a;border:1px solid #334155;border-radius:8px;padding:6px 12px;margin-bottom:8px;font-size:12px;color:#cbd5e1'>"
        f"<summary style='cursor:pointer;font-weight:700;color:#a78bfa'>&#129504; AI Savidiagnostika ir Savimokymo Ataskaita &nbsp;"
        f"<span style='font-weight:400;color:#94a3b8'>(Užblokuotos lygos: <b>{len(banned_lgs)}</b> &bull; Komandos: <b>{len(bad_tms)}</b> &bull; HOT lygos: <b>{len(hot_lgs)}</b>)</span></summary>"
        f"<div style='margin-top:8px;padding-top:8px;border-top:1px solid #1e293b;display:grid;gap:5px;font-size:11.5px'>"
        f"<div>&#9940; <b>Automatiškai užblokuotos nuostolingos lygos (&lt;55%):</b> <span style='color:#fca5a5'>{b_lgs_str}</span></div>"
        f"<div>&#128683; <b>Užblokuotos komandos (2+ pralaimėjimai):</b> <span style='color:#fca5a5'>{b_tms_str}</span></div>"
        f"<div>&#127941; <b>Prioritetinės HOT lygos (&ge;70%):</b> <span style='color:#4ade80'>{h_lgs_str}</span></div>"
        f"<div style='margin-top:4px;background:#090d14;padding:6px 8px;border-radius:6px;font-family:monospace;font-size:11px;color:#94a3b8'><b>&#128220; Paskutiniai sistemos įvykiai:</b><br>{logs_txt}</div>"
        f"</div></details>"
    )

TG_TOKEN = "9087161725:AAHkfZm0eat0ZXpJBkujHiYHXHkoDHHc_20"
TG_CHAT_ID = "5070353467"

def send_phone_alert(title, msg):
    try:
        u = "https://api." + "telegram.org/bot" + TG_TOKEN + "/sendMessage"
        txt = f"<b>{title}</b>" + chr(10) + str(msg)
        requests.post(u, json={"chat_id": TG_CHAT_ID, "text": txt, "parse_mode": "HTML"}, timeout=5)
    except Exception:
        pass

USER_PORT_FILE = os.path.join(DATA_DIR, "user_portfolio.json")

def manage_user_portfolio(df_all):
    up = {"bankroll": 100.0, "start": 100.0, "bets": []}
    if os.path.exists(USER_PORT_FILE):
        try:
            up = json.load(open(USER_PORT_FILE, encoding="utf-8"))
        except Exception:
            pass
    rmap = {}
    for _, r in df_all.iterrows():
        mn = strip_tags(r["Rungtynes"]).split("|")[-1].strip()
        rmap[mn] = str(r["Rezultatas"])
        rmap[match_key(r["Data (LT)"], r["_home"], r["_away"])] = str(r["Rezultatas"])
    for b in up.get("bets", []):
        if b.get("st") != "Laukiama":
            continue
        bm = str(b.get("m", "")).replace(" [CASHOUT]", "").strip()
        if " + " in bm and "COMBO (2x):" in str(b.get("p", "")):
            m_parts = [x.strip() for x in bm.split(" + ")]
            p_raw = str(b.get("p", "")).split("COMBO (2x):", 1)[-1].strip()
            p_parts = [x.strip() for x in p_raw.split(" + ")]
            if len(m_parts) == 2 and len(p_parts) == 2:
                r1, r2 = rmap.get(m_parts[0], ""), rmap.get(m_parts[1], "")
                if ":" in r1 and ("✅" in r1 or "❌" in r1) and ":" in r2 and ("✅" in r2 or "❌" in r2):
                    h1, a1 = map(int, r1.split("(")[0].strip().split(":"))
                    h2, a2 = map(int, r2.split("(")[0].strip().split(":"))
                    w1 = evaluate_bet_win(p_parts[0], h1, a1)
                    w2 = evaluate_bet_win(p_parts[1], h2, a2)
                    if w1 and w2:
                        b["st"] = "Laimeta"
                        b["rt"] = f"{h1}:{a1}✅ & {h2}:{a2}✅ (+{float(b['w']):.2f} €)"
                        up["bankroll"] = round(float(up["bankroll"]) + float(b["w"]), 2)
                        send_phone_alert("✅ COMBO LAIMĖJO!", f"{bm}\n💰 +{float(b['w']):.2f} €")
                    else:
                        b["st"] = "Pralaimeta"
                        b["rt"] = f"{h1}:{a1} & {h2}:{a2} (❌ -{float(b['s']):.2f} €)"
                else:
                    b["rt"] = f"{r1.split('(')[0].strip() or 'Laukia'} | {r2.split('(')[0].strip() or 'Laukia'}"
            continue
        pts = bm.split(" vs ")
        res = rmap.get(bm) or (rmap.get(match_key(b.get("d", ""), pts[0], pts[1])) if len(pts) == 2 else None)
        if not res:
            continue
        pk = str(b.get("p", ""))
        if ":" in res and ("\u2705" in res or "\u274c" in res):
            try:
                hg, ag = map(int, res.split("(")[0].strip().split(":"))
                won = evaluate_bet_win(pk, hg, ag)
                if won is None:
                    won = "\u2705" in res
                if won == "PUSH":
                    b["st"] = "Grazinta"
                    b["rt"] = f"{hg}:{ag} (↩️ Grąžinta {float(b['s']):.2f} €)"
                    up["bankroll"] = round(float(up["bankroll"]) + float(b["s"]), 2)
                elif won:
                    b["st"] = "Laimeta"
                    b["rt"] = f"{hg}:{ag} (✅ +{float(b['w']):.2f} €)"
                    up["bankroll"] = round(float(up["bankroll"]) + float(b["w"]), 2)
                else:
                    b["st"] = "Pralaimeta"
                    b["rt"] = f"{hg}:{ag} (❌ -{float(b['s']):.2f} €)"
            except Exception:
                pass
        elif "LIVE" in res:
            b["rt"] = res
            try:
                m_clk = re.search(r"LIVE [(]([^)]+)[)]", res)
                clk = m_clk.group(1).strip() if m_clk else ""
                is_bb = ":" in clk
                c_min = int(clk.split(":")[0].replace("'", "").split("+")[0]) if clk and clk[0].isdigit() else 0
                sc_m = re.search(r"\[(\d+):(\d+)\]", res)
                if sc_m:
                    hg, ag = int(sc_m.group(1)), int(sc_m.group(2))
                    sv, wv = float(b["s"]), float(b["w"])
                    if (is_bb and (hg + ag) >= 60 and (("1 -" in pk and hg - ag >= 18) or ("2 -" in pk and ag - hg >= 18))) or (not is_bb and 1 <= c_min <= 88 and (("1 -" in pk and hg - ag >= 2) or ("2 -" in pk and ag - hg >= 2))):
                        b["st"] = "Laimeta"
                        b["rt"] = f"⚡ EARLY PAYOUT ({hg}:{ag} | ✅ +{wv:.2f} €)"; send_phone_alert("⚡ EARLY PAYOUT!", f"{bm} ({hg}:{ag}) -> ✅ +{wv:.2f} €")
                        up["bankroll"] = round(float(up["bankroll"]) + wv, 2)
                    elif (is_bb and (hg + ag) >= 130 and 0 <= c_min <= 3 and (("1 -" in pk and 1 <= hg - ag <= 4) or ("2 -" in pk and 1 <= ag - hg <= 4))) or (not is_bb and 70 <= c_min <= 86 and (("1 -" in pk and hg - ag == 1) or ("2 -" in pk and ag - hg == 1))):
                        co_v = round(sv + (wv - sv) * 0.70, 2)
                        b["st"] = "Cashout"
                        b["m"] = f"{bm} [CASHOUT]"
                        b["w"] = co_v
                        b["rt"] = f"💰 CASHOUT ({hg}:{ag} | {co_v - sv:+.2f} €)"; send_phone_alert("💰 CASHOUT SUWEIKE!", f"{bm} ({hg}:{ag}) -> {co_v - sv:+.2f} €")
                        up["bankroll"] = round(float(up["bankroll"]) + co_v, 2)
            except Exception:
                pass

    today_s = datetime.now(LT_TZ).strftime("%Y-%m-%d")
    akt_u = [b for b in up["bets"] if b.get("st") == "Laukiama"]
    tod_u = sum(1 for b in up["bets"] if str(b.get("d", "")).startswith(today_s))
    jau_u = {str(b.get("m", "")).replace(" [CASHOUT]", "").strip() for b in up["bets"]}
    vip_kw = ("euroleague", "eurolyg", "champions league", "europa league", "conference league", "premier league", "laliga", "serie a", "serie b", "bundesliga", "ligue 1", "ligue 2", "eredivisie", "liga portugal", "primeira liga", "championship", "jupiler", "super lig", "ekstraklasa", "nba", "acb")

    if len(akt_u) < 4 and tod_u < 6 and float(up["bankroll"]) >= 5.0:
        singles_hi, combo_pool = [], []
        for _, r in df_all.iterrows():
            if str(r["Rezultatas"]) != "Dar neįvyko" or not is_within_12h(r["Data (LT)"]):
                continue
            lg = str(r.get("Lyga", "")).lower()
            if not any(v in lg for v in vip_kw):
                continue
            mn = strip_tags(r["Rungtynes"]).split("|")[-1].strip()
            if any(mn in x for x in jau_u):
                continue
            pm, km = float(r["Tikimybe_%"] or 0), float(r["Koeficientas"] or 1.5)
            if 1.60 <= km <= 2.05 and pm >= 58.0:
                singles_hi.append((pm * km, mn, str(r["Statymas"]), km, str(r["Data (LT)"]), str(r["Lyga"])))
            elif 1.34 <= km < 1.60 and pm >= 65.0:
                combo_pool.append((pm * km, mn, str(r["Statymas"]), km, str(r["Data (LT)"]), str(r["Lyga"])))
        singles_hi.sort(key=lambda x: x[0], reverse=True)
        combo_pool.sort(key=lambda x: x[0], reverse=True)

        # 1) Jei yra bent 2 stiprus mazi kof -> sujungiame juos i viena pelninga 2x COMBO (@1.85 - @2.40)!
        if len(combo_pool) >= 2 and float(up["bankroll"]) >= 5.0 and len(akt_u) < 4:
            a, b_leg = combo_pool[0], combo_pool[1]
            c_o = round(a[3] * b_leg[3], 2)
            bk_u = float(up["bankroll"])
            stk_u = round(min(bk_u, max(5.0, min(7.0, bk_u * 0.06))), 2)
            up["bankroll"] = round(bk_u - stk_u, 2)
            cm_name = f"{a[1]} + {b_leg[1]}"
            cm_pick = f"🔗 COMBO (2x): {a[2]} + {b_leg[2]}"
            up["bets"].insert(0, {
                "id": f"upc_{int(time.time())}_{len(up['bets'])}",
                "d": a[4], "lg": f"{a[5]} / {b_leg[5]}", "m": cm_name, "p": cm_pick, "o": c_o, "s": stk_u,
                "w": round(stk_u * c_o, 2), "st": "Laukiama", "rt": "⏳ COMBO paruoštas..."
            })
            jau_u.add(a[1]); jau_u.add(b_leg[1])
            akt_u.append(1)
            send_phone_alert("🔗 MANO PORTFELIS COMBO (2x)", f"⚽ {cm_name}\n📌 {cm_pick}\n📈 Bendras kof.: @{c_o} | Suma: {stk_u:.2f} €")

        # 2) Likusias vietas uzpildome tik stipriais @1.60 - @2.05 Single statymais!
        for _, mn, pn, kv, dv, lgn in singles_hi[:max(0, 4 - len(akt_u))]:
            bk_u = float(up["bankroll"])
            if bk_u < 5.0:
                break
            stk_u = round(min(bk_u, max(5.0, min(8.0, bk_u * 0.06))), 2)
            up["bankroll"] = round(bk_u - stk_u, 2)
            up["bets"].insert(0, {
                "id": f"up_{int(time.time())}_{len(up['bets'])}",
                "d": dv, "lg": lgn, "m": mn, "p": pn, "o": kv, "s": stk_u,
                "w": round(stk_u * kv, 2), "st": "Laukiama", "rt": "⏳ Paruošta žmogui..."
            })
            jau_u.add(mn)
            send_phone_alert("🎯 MANO PORTFELIS (@1.60+)", f"🏆 {lgn}\n⚽ {mn}\n📌 {pn} (@{kv})\n💶 Suma: {stk_u:.2f} €")

    safe_write_json(USER_PORT_FILE, up)
    return up

def build_user_port_html(up):
    bk = float(up.get("bankroll", 100.0))
    st_init = float(up.get("start", 100.0))
    bets = up.get("bets", [])
    in_p = sum(float(b["s"]) for b in bets if b.get("st") == "Laukiama")
    net = round((bk + in_p) - st_init, 2)
    clr = "#4ade80" if net >= 0 else "#f87171"
    w_c = sum(1 for b in bets if b.get("st") == "Laimeta")
    l_c = sum(1 for b in bets if b.get("st") == "Pralaimeta")
    co_c = sum(1 for b in bets if b.get("st") == "Cashout")
    up_days = {datetime.now(LT_TZ).strftime("%Y-%m-%d"): 0.0}
    for b in bets:
        d_k = str(b.get("d", ""))[:10]
        if not d_k:
            continue
        up_days.setdefault(d_k, 0.0)
        if b.get("st") in ("Laimeta", "Cashout"):
            up_days[d_k] = round(up_days[d_k] + (float(b["w"]) - float(b["s"])), 2)
        elif b.get("st") == "Pralaimeta":
            up_days[d_k] = round(up_days[d_k] - float(b["s"]), 2)
    day_pills = "<button type='button' onclick=\"filterUpDay('ALL',this)\" class='up-day-btn' style='padding:2px 7px;font-size:11px;background:#065f46;color:#fff;border:1px solid #34d399;border-radius:5px;cursor:pointer'>Visos</button> " + " ".join(
        f"<button type='button' onclick=\"filterUpDay('{dk}',this)\" class='up-day-btn' style='padding:2px 7px;font-size:11px;background:#081210;color:#cbd5e1;border:1px solid #1e293b;border-radius:5px;cursor:pointer'>{dk[5:]}: <b style='color:{('#4ade80' if dv>0 else ('#f87171' if dv<0 else '#94a3b8'))}'>{dv:+.2f} &#8364;</b></button>"
        for dk, dv in sorted(up_days.items(), reverse=True)
    )
    rows = ""
    for b in bets[:40]:
        st_b = b.get("st", "Laukiama")
        rbg = "#064e3b" if st_b == "Laimeta" else ("#450a0a" if st_b == "Pralaimeta" else ("#1e3a8a" if st_b == "Cashout" else "#0f172a"))
        d_day = html.escape(str(b.get("d", ""))[:10])
        m_esc = html.escape(str(b.get("m", "")))
        p_esc = html.escape(str(b.get("p", "")))
        s_val = float(b.get("s", 0))
        cp_txt = html.escape(f"{b.get('m','')} | {b.get('p','')} | {s_val:.2f} EUR", quote=True)
        rows += (
            f"<tr data-upday='{d_day}' style='background:{rbg}'>"
            f"<td style='padding:5px;color:#94a3b8'>{html.escape(str(b.get('d','')))}</td>"
            f"<td style='padding:5px;color:#93c5fd'>{html.escape(str(b.get('lg','')))}</td>"
            f"<td style='padding:5px;font-weight:700;color:#f8fafc'>{m_esc}</td>"
            f"<td style='padding:5px;color:#4ade80;font-weight:600'>{p_esc} <button onclick=\"navigator.clipboard.writeText('{cp_txt}');this.innerText='✅';setTimeout(()=>this.innerText='📋',1500)\" style='padding:1px 5px;font-size:10px;background:#1e293b;margin-left:4px' title='Kopijuoti'>📋</button></td>"
            f"<td style='padding:5px;color:#38bdf8;font-weight:700'>@{b.get('o','')}</td>"
            f"<td style='padding:5px'>{s_val:.2f} &#8364;</td>"
            f"<td style='padding:5px;color:#facc15'>{float(b.get('w',0)):.2f} &#8364;</td>"
            f"<td style='padding:5px'>{html.escape(str(b.get('rt','')))}</td></tr>"
        )
    if not rows:
        rows = "<tr><td colspan='8' style='padding:10px;text-align:center;color:#94a3b8'>Laukiama stipriausi&#371; elitini&#371; lyg&#371; (EuroLeague, Top-5) pasi&#363;lym&#371;...</td></tr>"
    return (
        f"<div id='userPortBox' class='card' style='border-left:5px solid #10b981;background:linear-gradient(180deg,#0b1917,#0d121c)'>"
        f"<div style='display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px'>"
        f"<div><b style='font-size:14px;color:#34d399'>&#128100; MANO PORTFELIS (100 &#8364; &#381;MOGAUS RE&#381;IMAS)</b> "
        f"<span style='font-size:11px;background:#065f46;color:#a7f3d0;padding:2px 8px;border-radius:10px'>Tik TOP lygos &bull; 5–8 &#8364; statymai</span></div>"
        f"<div style='display:flex;gap:12px;align-items:center;font-size:12.5px'>"
        f"<span>Likutis: <b style='color:#4ade80;font-size:15px'>{bk:.2f} &#8364;</b></span>"
        f"<span>Aktyvuose: <b>{in_p:.2f} &#8364;</b></span>"
        f"<span>Pelnas: <b style='color:{clr}'>{net:+.2f} &#8364;</b> ({w_c}W/{l_c}L/{co_c}CO)</span>"
        f"<button onclick='resetUserPort()' style='padding:3px 9px;font-size:11px;background:#1e293b;color:#fde047'>&#128260; Reset 100 &#8364;</button>"
        f"</div></div>"
        f"<div style='margin-bottom:7px;font-size:11.5px;color:#94a3b8;display:flex;flex-wrap:wrap;gap:5px;align-items:center'>&#128197; <b>Dienos (+/-):</b> {day_pills}</div>"
        f"<table id='upTbl' style='width:100%;font-size:12px;border-collapse:collapse'><thead><tr style='background:#081210;color:#34d399;text-align:left;font-size:11px;text-transform:uppercase'>"
        f"<th style='padding:5px'>Data</th><th style='padding:5px'>Lyga</th><th style='padding:5px'>Rungtyn&#279;s</th><th style='padding:5px'>Pasi&#363;lymas</th><th style='padding:5px'>Koef.</th><th style='padding:5px'>Suma</th><th style='padding:5px'>Galimas</th><th style='padding:5px'>B&#363;sena</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
    )

def manage_bankroll(df_all):
    st = {"bankroll": 1000.0, "bets": []}
    if os.path.exists(BANKROLL_FILE):
        try:
            with open(BANKROLL_FILE, encoding="utf-8") as f:
                st = json.load(f)
        except Exception:
            pass

    rmap, row_lookup = {}, {}
    for _, r in df_all.iterrows():
        mn_full = strip_tags(r["Rungtynes"]).split("|")[-1].strip()
        rmap[mn_full] = str(r["Rezultatas"])
        row_lookup[mn_full] = r
        row_lookup[match_key(r["Data (LT)"], r["_home"], r["_away"])] = r
        rmap[match_key(r["Data (LT)"], r["_home"], r["_away"])] = str(r["Rezultatas"])
        pts = mn_full.split(" vs ")
        if len(pts) == 2:
            k_short = ((norm_team(pts[0]).split() or [""])[0] + "__" + (norm_team(pts[1]).split() or [""])[0])
            rmap[k_short] = str(r["Rezultatas"])
    for b in st["bets"]:
        if b.get("st") == "Laukiama" and b.get("combo"):
            legs = b["combo"]
            done_cnt, all_ok, parts_rt = 0, True, []
            for lg_i in legs:
                lm = str(lg_i.get("m", "")).split("|")[-1].strip()
                l_pts = lm.split(" vs ")
                l_sh = ((norm_team(l_pts[0]).split() or [""])[0] + "__" + (norm_team(l_pts[1]).split() or [""])[0]) if len(l_pts) == 2 else lm
                l_res = rmap.get(lm) or rmap.get(l_sh) or ""
                if ":" in l_res and ("\u2705" in l_res or "\u274c" in l_res):
                    try:
                        hg, ag = map(int, l_res.split("(")[0].strip().split(":"))
                        w_leg = evaluate_bet_win(str(lg_i.get("p", "")), hg, ag)
                        if w_leg is None:
                            w_leg = "\u2705" in l_res
                        done_cnt += 1
                        if not w_leg:
                            all_ok = False
                        parts_rt.append(f"{hg}:{ag}{'\u2705' if w_leg else '\u274c'}")
                    except Exception:
                        pass
                elif "LIVE" in l_res:
                    parts_rt.append(l_res.split("LIVE")[-1].strip())
                else:
                    parts_rt.append("Laukia")
            if parts_rt:
                hedge_note = ""
                if len(parts_rt) == 2 and "\u2705" in parts_rt[0] and ":" in parts_rt[1] and "\u2705" not in parts_rt[1] and "\u274c" not in parts_rt[1]:
                    hedge_note = " | \U0001f6e1\ufe0f HEDGE (1 ivykis laimejo!)"
                b["rt"] = " | ".join(parts_rt) + hedge_note
            if done_cnt == len(legs):
                if all_ok:
                    b["st"] = "Laimeta"
                    b["settled_ts"] = time.time()
                    b["rt"] = f"{' & '.join(parts_rt)} (\u2705 +{float(b['w']):.2f} \u20ac)"
                    st["bankroll"] = round(float(st["bankroll"]) + float(b["w"]), 2)
                else:
                    b["st"] = "Pralaimeta"
                    b["settled_ts"] = time.time()
                    b["rt"] = f"{' & '.join(parts_rt)} (\u274c -{float(b['s']):.2f} \u20ac)"
            continue
        bm_clean = str(b.get("m", "")).replace(" [CASHOUT]", "").replace(" [PERKEISTA]", "").replace(" [PERKEISTA]", "").split("|")[-1].strip()
        b_pts = bm_clean.split(" vs ")
        b_short = ((norm_team(b_pts[0]).split() or [""])[0] + "__" + (norm_team(b_pts[1]).split() or [""])[0]) if len(b_pts) == 2 else bm_clean
        matched_res = rmap.get(bm_clean) or rmap.get(b_short) or (rmap.get(match_key(b.get("d", ""), b_pts[0], b_pts[1])) if len(b_pts) == 2 else None)
        if b.get("st") == "Laukiama" and matched_res:
            b["m"] = bm_clean
            res = matched_res
            pk = str(b.get("p", ""))
            if ":" in res and ("\u2705" in res or "\u274c" in res):
                try:
                    hg, ag = map(int, res.split("(")[0].strip().split(":"))
                    won = evaluate_bet_win(pk, hg, ag)
                    if won is None:
                        won = "\u2705" in res
                    if won == "PUSH":
                        b["st"] = "Grazinta"
                        b["settled_ts"] = time.time()
                        b["rt"] = f"{hg}:{ag} (\u21a9\ufe0f Gr\u0105\u017einta {float(b['s']):.2f} \u20ac)"
                        st["bankroll"] = round(float(st["bankroll"]) + float(b["s"]), 2)
                    elif won:
                        b["st"] = "Laimeta"
                        b["settled_ts"] = time.time()
                        b["rt"] = f"{hg}:{ag} (\u2705 +{float(b['w']):.2f} \u20ac)"
                        st["bankroll"] = round(float(st["bankroll"]) + float(b["w"]), 2)
                    else:
                        b["st"] = "Pralaimeta"
                        b["settled_ts"] = time.time()
                        b["rt"] = f"{hg}:{ag} (\u274c -{float(b['s']):.2f} \u20ac)"
                except Exception:
                    pass
            elif "LIVE" in res:
                b["rt"] = res
                try:
                    m_clock = re.search(r"LIVE [(]([^)]+)[)]", res)
                    clk_str = m_clock.group(1).strip() if m_clock else ""
                    is_bball_clk = ":" in clk_str
                    c_min = int(clk_str.split(":")[0].replace("'", "").split("+")[0]) if clk_str and clk_str[0].isdigit() else 0
                    sc_m = re.search(r"\[(\d+):(\d+)\]", res)
                    if sc_m:
                        hg, ag = int(sc_m.group(1)), int(sc_m.group(2))
                        stk_v = float(b["s"])
                        win_v = float(b["w"])
                        co_val = None
                        co_why = ""
                        if ("1 -" in pk and hg > ag) or ("2 -" in pk and ag > hg) or ("LIVE " in pk):
                            b["had_lead"] = True
                        # 00) EARLY PAYOUT: 2 ivarciu persvara futbole (ne veliau 88' min.) arba 18+ tasku persvara krepsinyje -> iskart 100% laimejimas!
                        is_early_win = False
                        if is_bball_clk and (hg + ag) >= 60:
                            if ("1 -" in pk and (hg - ag) >= 18) or ("2 -" in pk and (ag - hg) >= 18):
                                is_early_win = True
                        elif not is_bball_clk and 1 <= c_min <= 88:
                            if ("1 -" in pk and (hg - ag) >= 2) or ("2 -" in pk and (ag - hg) >= 2):
                                is_early_win = True
                        if is_early_win:
                            b["st"] = "Laimeta"
                            b["settled_ts"] = time.time()
                            b["rt"] = f"⚡ EARLY PAYOUT ({hg}:{ag} | ✅ +{win_v:.2f} €)"
                            st["bankroll"] = round(float(st["bankroll"]) + win_v, 2)
                            continue
                        # 0) Raudonos korteles apsauga: jei musu komanda gavo raudona kortele -> momentinis Cashout!
                        b_rc = rc_map.get(match_key(b.get("d", ""), *(b_pts + ["", ""])[:2]), (0, 0)) if len(b_pts) == 2 else (0, 0)
                        if (("1 -" in pk or "1X -" in pk) and b_rc[0] > 0) or (("2 -" in pk or "X2 -" in pk) and b_rc[1] > 0):
                            co_val = round(stk_v * 0.60, 2)
                            co_why = f"?? RED CARD {hg}:{ag}"
                        elif is_bball_clk:
                            # Krepsinio Q4 finisas (bendra tasku suma >= 130, likus 0-3 min.)
                            if (hg + ag) >= 130 and 0 <= c_min <= 3:
                                if ("1 -" in pk and 1 <= hg - ag <= 4) or ("2 -" in pk and 1 <= ag - hg <= 4):
                                    co_val = round(stk_v + (win_v - stk_v) * 0.72, 2)
                                    co_why = f"Q4 {clk_str} {hg}:{ag}"
                                elif ("1 -" in pk and ag - hg >= 8) or ("2 -" in pk and hg - ag >= 8):
                                    co_val = round(stk_v * 0.35, 2)
                                    co_why = f"Q4 {clk_str} {hg}:{ag}"
                        else:
                            # Futbolas (48'-86' min.)
                            if 68 <= c_min <= 86 and (("1 -" in pk and hg - ag == 1) or ("2 -" in pk and ag - hg == 1)):
                                co_val = round(stk_v + (win_v - stk_v) * 0.68, 2)
                                co_why = f"{c_min}' {hg}:{ag}"
                            elif 60 <= c_min <= 78 and "OVER 2.5" in pk and (hg + ag) == 0:
                                co_val = round(stk_v * 0.45, 2)
                                co_why = f"{c_min}' 0:0"
                            elif 48 <= c_min <= 85 and b.get("had_lead") and hg == ag:
                                co_val = round(stk_v * 0.55, 2)
                                co_why = f"PANIC {c_min}' {hg}:{ag}"
                            elif 54 <= c_min <= 84 and ((("1 -" in pk or "1X -" in pk) and ag - hg >= 1) or (("2 -" in pk or "X2 -" in pk) and hg - ag >= 1)):
                                co_val = round(stk_v * 0.35, 2)
                                co_why = f"{c_min}' {hg}:{ag}"
                        if co_val is not None and co_val > 0:
                            diff_co = round(co_val - stk_v, 2)
                            b["st"] = "Cashout"
                            b["settled_ts"] = time.time()
                            b["w"] = co_val
                            if "CASHOUT" not in str(b.get("m", "")):
                                b["m"] = f"{b['m']} [CASHOUT]"
                            b["rt"] = f"💰 CASHOUT ({co_why} | {diff_co:+.2f} €)"
                            st["bankroll"] = round(float(st["bankroll"]) + co_val, 2)
                except Exception:
                    pass
        if b.get("st") == "Laukiama" and not b.get("combo"):
            try:
                dt_b = datetime.strptime(str(b.get("d", ""))[:16], "%Y-%m-%d %H:%M").replace(tzinfo=LT_TZ)
                sec_to_start = (dt_b - datetime.now(LT_TZ)).total_seconds()
                if 0 < sec_to_start <= 18000 and not b.get("rebet_5h"):
                    b_mk = match_key(b.get("d", ""), *(b_pts + ["", ""])[:2]) if len(b_pts) == 2 else bm_clean
                    cur_r = row_lookup.get(bm_clean) if bm_clean in row_lookup else row_lookup.get(b_mk)
                    if cur_r is not None and bool(cur_r.get("_has_odds", False)):
                        new_pick_raw = str(cur_r.get("Statymas", ""))
                        new_odd = float(cur_r.get("Koeficientas", b.get("o", 1.5)) or b.get("o", 1.5))
                        old_p_full = str(b.get("p", ""))
                        tag_prefix = old_p_full.split(":")[0] + ": " if ":" in old_p_full else "🤖 AI VALUE: "
                        if ("DNB" in tag_prefix) and (new_pick_raw.startswith("1 - ") or new_pick_raw.startswith("2 - ")):
                            new_pick_raw = "DNB " + new_pick_raw
                        updated_p = f"{tag_prefix}{new_pick_raw}"
                        old_side = "1" if " 1 -" in old_p_full else ("2" if " 2 -" in old_p_full else "")
                        new_side = "1" if " 1 -" in updated_p else ("2" if " 2 -" in updated_p else "")
                        if old_side and new_side and old_side != new_side:
                            co_pre = round(float(b["s"]) * 0.94, 2)
                            b["st"] = "Cashout"
                            b["settled_ts"] = time.time()
                            b["w"] = co_pre
                            b["m"] = f"{bm_clean} [CASHOUT]"
                            b["rt"] = f"💰 PRE-MATCH CASHOUT (Sudėčių pokytis | {co_pre - float(b['s']):+.2f} €)"
                            st["bankroll"] = round(float(st["bankroll"]) + co_pre, 2)
                        elif new_odd < float(b.get("o", 0)) - 0.03 and updated_p == old_p_full:
                            clv_p = round(((float(b["o"]) - new_odd) / new_odd) * 100, 1)
                            if "+CLV" not in str(b.get("p", "")):
                                b["p"] = f"{old_p_full} [📈 +CLV +{clv_p}%]"
                        elif updated_p != old_p_full or abs(new_odd - float(b.get("o", 0))) >= 0.03:
                            b["p"] = updated_p
                            b["o"] = round(new_odd, 2)
                            b["w"] = round(float(b["s"]) * round(new_odd, 2), 2)
                            b["m"] = f"{bm_clean} [PERKEISTA]"
                            b["rt"] = "🔄 PERKEISTA (<=5h iki pradžios)"
                        b["rebet_5h"] = True
            except Exception:
                pass
        if b.get("st") == "Laukiama" and not matched_res:
            try:
                dt_b = datetime.strptime(str(b.get("d", ""))[:16], "%Y-%m-%d %H:%M").replace(tzinfo=LT_TZ)
                if (datetime.now(LT_TZ) - dt_b).total_seconds() > 7500:
                    rt_s = str(b.get("rt", ""))
                    if "[" in rt_s and ":" in rt_s and "]" in rt_s:
                        sc_part = rt_s.split("[")[-1].split("]")[0]
                        hg, ag = map(int, sc_part.split(":"))
                        won = evaluate_bet_win(str(b.get("p", "")), hg, ag)
                        if won:
                            b["st"] = "Laimeta"
                            b["settled_ts"] = time.time()
                            b["rt"] = f"{hg}:{ag} (\u2705 +{float(b['w']):.2f} \u20ac)"
                            st["bankroll"] = round(float(st["bankroll"]) + float(b["w"]), 2)
                        else:
                            b["st"] = "Pralaimeta"
                            b["settled_ts"] = time.time()
                            b["rt"] = f"{hg}:{ag} (\u274c -{float(b['s']):.2f} \u20ac)"
                    elif (datetime.now(LT_TZ) - dt_b).total_seconds() > 8100:
                        b["st"] = "Pralaimeta"
                        b["settled_ts"] = time.time()
                        b["rt"] = f"N\u0117ra transliacijos (\u274c -{float(b['s']):.2f} \u20ac)"
            except Exception:
                pass



    sm_drops = update_smart_money(df_all)
    rc_map = check_live_red_cards()
    pt_mults = get_pick_type_multipliers()
    bad_teams, weak_patterns = learn_from_mistakes()
    streak_mult, _, hot_lgs = get_streak_and_hot_leagues()
    akt = [b for b in st["bets"] if b.get("st") == "Laukiama"]
    jau = {str(b.get("m", "")).replace(" [CASHOUT]", "").replace(" [PERKEISTA]", "").split("|")[-1].strip() for b in st["bets"]} | {match_key(b.get("d", ""), *(str(b.get("m", "")).replace(" [CASHOUT]", "").replace(" [PERKEISTA]", "").split(" vs ") + ["", ""])[:2]) for b in st["bets"]}
    today_d = datetime.now(LT_TZ).strftime("%Y-%m-%d")
    today_net = sum(
        (float(b["w"]) - float(b["s"])) if b.get("st") in ("Laimeta", "Cashout") else (-float(b["s"]) if b.get("st") == "Pralaimeta" else 0.0)
        for b in st.get("bets", []) if str(b.get("d", "")).startswith(today_d)
    )
    today_str = datetime.now(LT_TZ).strftime("%Y-%m-%d")
    today_cnt = sum(1 for b in st.get('bets', []) if str(b.get('d', '')).startswith(today_str))
    if len(akt) < 10 and today_cnt < 30 and float(st["bankroll"]) >= 10.0 and -80.0 < today_net < 120.0:
        # Strategija A: 2-Fold Saugus Ekspresas is 2 geriausiu GREEN macu (@1.30 - @1.58)
        has_combo = any(b.get("st") == "Laukiama" and b.get("combo") for b in st["bets"])
        if not has_combo and float(st["bankroll"]) >= 25.0:
            g_legs = []
            for _, r in df_all.iterrows():
                if str(r["Rezultatas"]) not in ("Dar ne\u012fvyko", "Dar ne\u012fvyko") or not is_within_12h(r["Data (LT)"]) or not bool(r.get("_has_odds", False)):
                    continue
                mn = strip_tags(r["Rungtynes"]).split("|")[-1].strip()
                if mn in jau:
                    continue
                pm, km = float(r["Tikimybe_%"] or 0), float(r["Koeficientas"] or 1.5)
                if 1.32 <= km <= 1.62 and pm >= 66.0:
                    g_legs.append((pm, mn, str(r["Statymas"]), km, str(r["Data (LT)"])))
            g_legs.sort(key=lambda x: x[0], reverse=True)
            if len(g_legs) >= 2:
                l1, l2 = g_legs[0], g_legs[1]
                c_odd = round(l1[3] * l2[3], 2)
                sm_c = 25.0
                st["bankroll"] = round(float(st["bankroll"]) - sm_c, 2)
                st["bets"].insert(0, {
                    "id": f"cmb_{int(time.time())}",
                    "d": l1[4],
                    "m": f"{l1[1]} + {l2[1]}",
                    "p": f"\U0001F517 EKSPRESAS (2x): {l1[2]} + {l2[2]}",
                    "sp": "\u26bd Futbolas", "o": c_odd,
                    "s": sm_c,
                    "w": round(sm_c * c_odd, 2),
                    "st": "Laukiama",
                    "rt": "Laukia 2 \u012fvyki\u0173...",
                    "combo": [{"m": l1[1], "p": l1[2]}, {"m": l2[1], "p": l2[2]}]
                })
                jau.add(l1[1]); jau.add(l2[1])

        core_v, mid_v, high_r = [], [], []
        # Strategija B: LIVE 70'+ Velyvo ivarcio Sniper & Favorito Comeback 1X (0:1)
        for _, r in df_all.iterrows():
            rz = str(r["Rezultatas"])
            if "LIVE" not in rz or "[" not in rz:
                continue
            mn = strip_tags(r["Rungtynes"]).split("|")[-1].strip()
            if mn in jau or match_key(r["Data (LT)"], r["_home"], r["_away"]) in jau:
                continue
            try:
                m_min = re.search(r"LIVE [(]([0-9]+)", rz)
                cur_m = int(m_min.group(1)) if m_min else 0
                hg, ag = map(int, rz.split("[")[-1].split("]")[0].split(":"))
                pm, km = float(r["Tikimybe_%"] or 0), float(r["Koeficientas"] or 1.65)
                if False and 70 <= cur_m <= 83:
                    nxt_line = (hg + ag) + 0.5
                    core_v.append((1.15, mn, f"OVER {nxt_line} (V\u0117lyvas \u012fvartis)", 1.92, str(r["Data (LT)"]), True, "SNIPER"))
                elif 12 <= cur_m <= 35 and hg == 0 and ag == 1 and pm >= 64.0 and bool(r.get("_has_odds", False)):
                    hm_n = mn.split(" vs ")[0]
                    core_v.append((1.12, mn, f"1X - {hm_n} arba Lyg. (Comeback)", 1.85, str(r["Data (LT)"]), True, "COMEBACK"))
            except Exception:
                pass
        banned_lgs = set()
        if os.path.exists(HISTORY_FILE):
            try:
                _hdf = pd.read_csv(HISTORY_FILE)
                _bg = _hdf[_hdf["Statusas"].isin(["Laimeta", "Pralaimeta"])]
                for _lg, _g in _bg.groupby("Lyga"):
                    if not any(v in str(_lg).lower() for v in ("euroleague", "eurolyg", "champions league", "premier league", "serie a", "laliga", "bundesliga")) and len(_g) >= 2 and (len(_g[_g["Statusas"] == "Laimeta"]) / len(_g)) < 0.55:
                        banned_lgs.add(str(_lg))
            except Exception:
                pass

        for _, r in df_all.iterrows():
            rz = str(r["Rezultatas"])
            ilv = "LIVE" in rz
            if (rz not in ("Dar ne\u012fvyko", "Dar ne\u012fvyko") and not ilv) or not is_within_12h(r["Data (LT)"]):
                continue
            lg_now = str(r.get("Lyga", ""))
            if lg_now in banned_lgs:
                continue
            has_real_odds = bool(r.get("_has_odds", False))
            if not has_real_odds and not ilv:
                continue
            sp_now = str(r.get("_sport", "Football"))
            st_pick = str(r.get("Statymas", ""))
            pm, km = float(r["Tikimybe_%"] or 0), float(r["Koeficientas"] or 1.65)
            if norm_team(r["_home"]) in bad_teams or norm_team(r["_away"]) in bad_teams:
                continue
            if ("OVER" in weak_patterns and "OVER" in st_pick and pm < 64.0) or ("AWAY" in weak_patterns and st_pick.startswith("2 -") and pm < 65.0):
                continue
            if sp_now == "Basketball" and (pm < 68.0 or st_pick.startswith("2 -")):
                continue
            mn = strip_tags(r["Rungtynes"]).split("|")[-1].strip()
            if mn in jau or match_key(r["Data (LT)"], r["_home"], r["_away"]) in jau:
                continue
            if km < 1.42 or km > 2.25:
                continue
            _mk_s = "_".join(match_key(r["Data (LT)"], r["_home"], r["_away"]))
            _drop_pct = sm_drops.get(_mk_s, 0.0)
            c_score, c_why = calculate_consensus_score(r, sm_drops, hot_lgs, pt_mults, [])
            if c_score < 66 and not ilv and sharpe_value_score(pm, km) < 0.03:
                continue
            _sh_edge = sharpe_value_score(pm, km)
            _ou_bonus = 0.06 if ("OVER" in st_pick or "UNDER" in st_pick) else 0.0
            ev_score = ((pm / 100.0) * km) + (c_score / 400.0) + max(0.0, _sh_edge * 0.35) + _ou_bonus
            if _drop_pct >= 8.0 and "SMART MONEY" not in str(r["Statymas"]):
                r = r.copy(); r["Statymas"] = f"📉 SMART MONEY (-{_drop_pct}%): {r['Statymas']}"
            if 1.42 <= km <= 1.92 and pm >= 58.0 and (not ilv or pm >= 68.0):
                core_v.append((ev_score + (0.06 if ilv else 0), mn, str(r["Statymas"]), km, str(r["Data (LT)"]), ilv, "CORE"))
            elif 1.90 < km <= 2.28 and pm >= 50.0:
                mid_v.append((ev_score + (0.04 if ilv else 0), mn, str(r["Statymas"]), km, str(r["Data (LT)"]), ilv, "MID"))

        core_v.sort(key=lambda x: x[0], reverse=True)
        mid_v.sort(key=lambda x: x[0], reverse=True)
        high_r.sort(key=lambda x: x[0], reverse=True)
        for ev_s, mn, pn, kv, dv, lvf, tier in (core_v[:6] + mid_v[:4] + high_r[:3]):
            if len([b for b in st["bets"] if b.get("st") == "Laukiama"]) >= 16 or mn in jau or float(st["bankroll"]) < 10.0:
                continue
            bk_now = float(st["bankroll"])
            _m_cat = "OVER" if ("OVER" in pn or "UNDER" in pn) else ("DNB" if "DNB" in pn else ("DC" if ("1X" in pn or "X2" in pn) else ("HOME" if pn.startswith("1 -") else "AWAY")))
            _w_mult = pt_mults.get(_m_cat, 1.0) * streak_mult
            if tier == "CORE":
                sm = round(min(bk_now, max(15.0, min(24.0, bk_now * max(0.014, min(0.032, (((pm / 100.0) * km - 1.0) / max(0.35, km - 1.0)) * 0.28)) * _w_mult))), 0)
                tg = "\u26a1 LIVE SNIPER" if tier == "SNIPER" else ("\U0001F504 COMEBACK" if tier == "COMEBACK" else ("\U0001F534 AI LIVE" if lvf else "\U0001F916 AI VALUE"))
            elif tier == "MID":
                sm = round(min(bk_now, max(16.0, min(30.0, bk_now * 0.025))), 0)
                if pn.startswith("1 - ") or pn.startswith("2 - "): pn = "DNB " + pn
                tg = "\U0001F6E1\ufe0f AI DNB SMART"
            else:
                sm = round(min(bk_now, max(10.0, min(18.0, bk_now * 0.015))), 0)
                tg = "\U0001F525 AI RIZIKA"
            st["bankroll"] = round(bk_now - sm, 2)
            st["bets"].insert(0, {
                "id": f"ai_{int(time.time())}_{len(st['bets'])}",
                "d": dv,
                "m": mn,
                "p": f"{tg}: {pn}",
                "sp": ("\U0001f3c0 Krep\u0161inis" if detect_sport(str(r.get("Lyga", "")), str(r.get("_sport", "Football"))) == "Basketball" else "\u26bd Futbolas"), "o": kv,
                "s": sm,
                "w": round(sm * kv, 2),
                "st": "Laukiama",
                "rt": f"{tg} pastate..."
            })
            jau.add(mn); jau.add(match_key(dv, *(mn.split(" vs ") + ["", ""])[:2]))

    # Automatinis dublikatu saugiklis pries issaugant
    _seen_b, _clean_b = set(), []
    for _b in st.get("bets", []):
        _pts = str(_b.get("m", "")).replace(" [CASHOUT]", "").replace(" [PERKEISTA]", "").split("|")[-1].strip().split(" vs ")
        _dk = match_key(_b.get("d", ""), _pts[0], _pts[1]) if len(_pts) == 2 else (str(_b.get("d", ""))[:10], str(_b.get("m", "")).lower())
        if _dk not in _seen_b:
            _seen_b.add(_dk)
            _clean_b.append(_b)
    st["bets"] = _clean_b

    safe_write_json(BANKROLL_FILE, st)
    return st


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="lt"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Betting Bot &mdash; Live</title>
<style>
*{box-sizing:border-box}body{font-family:system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif;margin:0 auto;max-width:1440px;padding:12px 16px;background:#070a10;color:#cbd5e1;font-size:13px;line-height:1.4}
.card{background:#0d121c;border:1px solid #1a2234;border-radius:10px;padding:11px 16px;margin-bottom:10px}.flex{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
button{font-weight:600;border-radius:7px;border:1px solid #263147;padding:6px 11px;cursor:pointer;background:#141c2b;color:#cbd5e1;font-size:12px}button:hover{background:#1e293b;color:#fff}
input,select{border-radius:6px;border:1px solid #263147;background:#080c14;color:#e2e8f0;padding:5px 8px;font-size:12px}
@keyframes rPulse{0%,100%{background-color:#1c0d12}50%{background-color:#2b121a}}
@keyframes yPulse{0%,100%{background-color:#261e09;box-shadow:inset 0 0 0 1px rgba(250,204,21,0.35)}50%{background-color:#42330d;box-shadow:inset 0 0 0 1px rgba(250,204,21,0.85)}}.yellow-blink{animation:yPulse 1.8s infinite ease-in-out!important;color:#fde047!important}
@keyframes gFlash{0%,100%{background-color:#065f46}50%{background-color:#10b981;color:#fff}}.goal-flash{animation:gFlash 1.5s infinite ease-in-out!important}.risky-glow,table.mt td[style*='#241015']{animation:rPulse 2.5s infinite ease-in-out!important;color:#fca5a5!important}
table.mt{width:100%;background:#0d121c!important;color:#cbd5e1!important;border-collapse:collapse;border-radius:10px;overflow:hidden;border:1px solid #1a2234;font-size:12.5px}
table.mt th{background:#090d14!important;color:#38bdf8!important;padding:9px 6px!important;text-align:left;font-size:11px;text-transform:uppercase;border-bottom:1px solid #1a2234!important}
table.mt td{padding:9px 8px!important;border-bottom:1px solid #151d2b!important;border-right:none!important;border-left:none!important}table.mt tbody tr:hover td{filter:brightness(1.25)}
table.mt tbody tr{cursor:pointer}
@media(max-width:768px){
  table.mt,table.mt thead,table.mt tbody,table.mt th,table.mt td,table.mt tr{display:block;width:100%}
  table.mt thead{display:none}
  table.mt tbody tr{margin-bottom:10px;border:1px solid #1e293b!important;border-radius:10px;padding:8px!important;background:#0b101b!important}
  table.mt td{display:flex;justify-content:space-between;align-items:center;padding:5px 6px!important;border-bottom:1px dashed #1e293b!important;text-align:right}
  table.mt td:last-child{border-bottom:none!important}
}
body.light-mode{background:#f1f5f9;color:#0f172a}
body.light-mode .card{background:#ffffff;border-color:#cbd5e1;color:#0f172a}
body.light-mode button{background:#e2e8f0;color:#0f172a;border-color:#cbd5e1}
body.light-mode button:hover{background:#cbd5e1}
body.light-mode input,body.light-mode select{background:#ffffff;color:#0f172a;border-color:#94a3b8}
body.light-mode table.mt{background:#ffffff!important;color:#0f172a!important;border-color:#cbd5e1}
body.light-mode table.mt th{background:#e2e8f0!important;color:#0369a1!important}
body.light-mode table.mt tbody tr{background:#ffffff!important}
body.light-mode table.mt tbody tr td b{color:#0f172a!important}
</style></head><body>
<div id="guestLock" style="position:fixed;inset:0;background:#070a10;z-index:99999;display:flex;align-items:center;justify-content:center;padding:16px">
  <div style="background:#0d121c;border:1px solid #1e293b;border-radius:14px;padding:28px 24px;max-width:340px;width:100%;text-align:center;box-shadow:0 20px 50px rgba(0,0,0,0.7)">
    <div style="font-size:32px;margin-bottom:8px">&#128274;</div>
    <h3 style="margin:0 0 6px;color:#f8fafc;font-size:17px">Privati prieiga</h3>
    <p style="margin:0 0 16px;color:#94a3b8;font-size:12px">&#302;veskite sve&#269;io PIN kod&#261;, kad per&#382;i&#363;r&#279;tum&#279;te AI statymus</p>
    <input id="guestPinIn" type="password" inputmode="numeric" maxlength="10" placeholder="PIN kodas" onkeydown="if(event.key==='Enter')checkGuestPin()" style="width:100%;padding:10px;text-align:center;font-size:16px;letter-spacing:4px;margin-bottom:10px;border-radius:8px;border:1px solid #334155;background:#080c14;color:#fff">
    <button onclick="checkGuestPin()" style="width:100%;padding:10px;background:#2563eb;color:#fff;border:none;border-radius:8px;font-size:13px;font-weight:700">Prisijungti</button>
    <div id="guestErr" style="color:#f87171;font-size:12px;margin-top:8px;display:none">Neteisingas PIN kodas</div>
  </div>
</div>
<script>
const GUEST_PIN='1337';
function checkGuestPin(){
  let v=document.getElementById('guestPinIn').value.trim();
  if(v===GUEST_PIN){localStorage.setItem('guest_ok',GUEST_PIN);document.getElementById('guestLock').style.display='none';}
  else{document.getElementById('guestErr').style.display='block';}
}
if(localStorage.getItem('guest_ok')===GUEST_PIN){document.getElementById('guestLock').style.display='none';}
</script>
<div class="card flex">
  <span>&#128176; BANKROLL: <b id="bankVal" style="color:#4ade80;font-size:17px">__INIT_BANK__ &#8364;</b></span>
  <span>&#128202; Aktyviuose: <b id="inPlayVal">__INIT_INPLAY__ &#8364;</b></span>
  <span>&#128176; Cashout: <b id="cashoutVal" style="color:#60a5fa">__INIT_CASHOUT__ &#8364;</b></span>
  <span>&#128197; &#352;iandien: <b id="todayPnlVal" style="color:__TODAY_CLR__">__INIT_TODAY__ &#8364;</b> <span style="font-size:11px;color:#94a3b8">(__GUARD_TXT__)</span></span>
  <span>&#128200; ROI: <b id="roiVal" style="color:__ROI_CLR__">__INIT_ROI__%</b></span>
  <span>&#127942; Max laim.: <b id="maxWinVal" style="color:#facc15">+__MAX_WIN__ &#8364;</b></span>
  __STREAK_BADGE__
  <span id="liveClock" onclick="secLeft=120;silentRefresh()" title="Spustel&#279;kite, kad atnaujintum&#279;te dabar" style="cursor:pointer;color:#38bdf8;font-family:monospace;font-size:12px;background:#090d14;padding:4px 8px;border-radius:6px;border:1px solid #1e293b">&#128994; LIVE &#8226; __UPDATED__ (120s) &#128260;</span>
  <div style="margin-left:auto;display:flex;gap:6px"><button id="vpsScanBtn" onclick="vpsCtrl('refresh_now')" style="background:#0369a1;color:#e0f2fe">&#9889; Skenuoti</button>
    <button id="vpsPauseBtn" onclick="vpsCtrl('toggle_pause')" style="background:#334155;color:#fde047">&#9208;&#65039; Statymai: &#302;J.</button>
    <button onclick="vpsSetBank()" style="background:#1e293b;color:#38bdf8">&#128176; Balansas</button>
    <button id="thmBtn" onclick="toggleTheme()" style="background:#1e293b;color:#fde047" title="Perjungti tem&#261;">&#9728;&#65039; Tema</button>
    <button id="sndBtn" onclick="toggleSound()" style="background:#1e293b;color:#94a3b8" title="Garso prane&#353;imai">&#128263; Garsas</button>
    <button onclick="lockGuest()" style="background:#1e293b;color:#94a3b8" title="U&#382;rakinti ekran&#261;">&#128274; U&#382;rakinti</button></div>
</div>
__USER_PORT_BOX__
<div id="myBetsBox" class="card" style="display:none;border-left:5px solid #2563eb">
  <div style="display:flex;justify-content:space-between;align-items:center">
    <b>&#129534; AI IR ADMIN STATYMAI <span style="margin-left:8px;font-size:11px;background:#064e3b;color:#4ade80;padding:3px 8px;border-radius:12px;border:1px solid #059669">&#128994; GYVAI STATO BOTAS</span></b>
    <div style="display:flex;gap:5px;flex-wrap:wrap">
      <button onclick="betView='ALL';rM()" style="padding:4px 8px;font-size:11px;background:#1e3a8a">Visi</button>
      <button onclick="betView='ACT';rM()" style="padding:4px 8px;font-size:11px;background:#065f46">&#9203; Tik aktyv&#363;s</button>
      <button onclick="betView='CO';rM()" style="padding:4px 8px;font-size:11px;background:#1d4ed8">&#128176; Tik Cashout</button>
      <button onclick="clearFin()" style="padding:4px 8px;font-size:11px;background:#1e293b">I&#353;valyti baigtus</button>
    </div>
  </div>
  <table style="width:100%;margin-top:8px;font-size:12px;border-collapse:collapse"><thead><tr style="background:#090d14;color:#38bdf8;text-align:left;font-size:11px;text-transform:uppercase"><th style="padding:6px">Data (LT)</th><th style="padding:6px">Rungtyn&#279;s</th><th style="padding:6px">Statymas</th><th style="padding:6px">Koef.</th><th style="padding:6px">Suma</th><th style="padding:6px">Galimas</th><th style="padding:6px">B&#363;sena / Rezultatas</th></tr></thead><tbody id="myBetsBody"></tbody></table>
</div>
__TOP3_BOX__
<div class="card flex" id="filterBar" style="gap:6px">
  <button data-tg="ALL" onclick="flt('ALL')" style="background:#1e3a8a;color:#fff;border-color:#60a5fa">Visi</button>
  <span style="color:#334155">|</span>
  <button data-tg="AZIJA" onclick="flt('AZIJA')" style="background:#0f766e;color:#ccfbf1">&#127759; Azija</button>
  <button data-tg="FUTBOLAS" onclick="flt('FUTBOLAS')" style="background:#064e3b;color:#6ee7b7">&#9917; Futbolas</button>
  <button data-tg="KREPSINIS" onclick="flt('KREPSINIS')" style="background:#7c2d12;color:#fdba74">&#127936; Krep&#353;inis</button>
  <span style="color:#334155">|</span>
  <button data-tg="UCL" onclick="flt('UCL')" style="background:#1d4ed8;color:#dbeafe">&#11088; Champions League</button>
  <button data-tg="UECL" onclick="flt('UECL')" style="background:#15803d;color:#dcfce7">&#128994; Conference League</button>
  <button data-tg="EUROLYGA" onclick="flt('EUROLYGA')" style="background:#581c87;color:#e9d5ff">&#127942; Eurolyga</button>
  <button data-tg="UEL" onclick="flt('UEL')" style="background:#c2410c;color:#ffedd5">&#128992; Europa League</button>
  <span style="color:#334155">|</span>
  <button data-tg="GREEN" onclick="flt('GREEN')" style="background:#052e16;color:#4ade80">&#128994; GREEN</button>
  <button data-tg="LIVE" onclick="flt('LIVE')" style="background:#450a0a;color:#fca5a5">&#128308; LIVE (__LIVE_CNT__)</button>
  <button data-tg="NEXT3H" onclick="flt('NEXT3H')" style="background:#1e3a8a;color:#93c5fd">&#9200; Per 3 val.</button>
  <button data-tg="YELLOW" onclick="flt('YELLOW')" style="background:#422006;color:#facc15">&#128993; MEDIUM</button>
  <button data-tg="RED" onclick="flt('RED')" style="background:#4c0519;color:#fb7185">&#128308; RISKY</button>
  <span style="color:#334155">|</span>
  <select id="fS" onchange="apF()"><option value="">Visos &#353;alys / regionai (A-&#381;)</option>__OPT_SALYS__</select>
  <select id="fL" onchange="apF()"><option value="">Visos lygos (A-&#381;)</option>__OPT_LYGOS__</select>
  <input id="sB" onkeyup="apF()" placeholder="Ie&#353;koti komandos...">
  <button id="histBtn" onclick="togH()" style="background:#6d28d9;margin-left:auto">&#128220; Istorija (__HIST_CNT__)</button>
</div>
<div id="hBox" class="card" style="display:none;border:2px solid #8b5cf6">
  <div style="display:flex;justify-content:flex-end;margin-bottom:6px"><button onclick="exportHistCSV()" style="background:#0f766e;color:#ccfbf1;padding:4px 10px;font-size:11.5px">&#128229; Eksportuoti CSV</button></div>
  __HIST_SUM__
  <table style="width:100%;font-size:12px;border-collapse:collapse"><thead><tr style="background:#090d14;color:#38bdf8;text-align:left;font-size:11px;text-transform:uppercase"><th style="padding:6px">Data (LT)</th><th style="padding:6px">Lyga</th><th style="padding:6px">Rungtyn&#279;s</th><th style="padding:6px">Statymas</th><th style="padding:6px">Rezultatas</th><th style="padding:6px">Statusas</th></tr></thead><tbody id="histBody">__HIST_ROWS__</tbody></table>
</div>
<div class="card" style="padding:0;overflow:hidden;border:1px solid #1e293b">
  <div onclick="togMain()" style="cursor:pointer;background:#0f172a;padding:10px 16px;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #1e293b">
    <span id="mainHdr" style="font-weight:700;color:#38bdf8;font-size:13px">&#128202; VISI DIENOS MA&#268;AI (__COUNT__) &mdash; <span style="font-weight:400;color:#94a3b8;font-size:12.5px">__AI_STATUS__ | __UPDATED__</span></span>
    <span id="togMainIcon" style="background:#1e293b;color:#e2e8f0;padding:4px 10px;border-radius:6px;font-size:12.5px;font-weight:600">&#9660; Suskleisti</span>
  </div>
  <div id="mainTblWrap" style="padding:8px">__MAIN_TABLE__</div>
</div>
<script id="aiData" type="application/json">__AI_JSON__</script>
<script>
const PIN='9999',KM='b_m_v5';
let AI=JSON.parse(document.getElementById('aiData').textContent),tg='ALL',betView='ALL',matchCnt=__COUNT__;
function lockGuest(){localStorage.removeItem('guest_ok');document.getElementById('guestLock').style.display='flex';}
function isA(){return true;}
function toggleAdmin(){if(isA()){localStorage.removeItem('adm');apA();return}if(prompt('Iveskite Admin PIN koda:')===PIN){localStorage.setItem('adm','1');apA()}}
function apA(){let b=document.getElementById('adminBtn');if(b)b.innerText='Admin Aktyvus';}
function clearFin(){let l=JSON.parse(localStorage.getItem(KM)||'[]').filter(x=>x.st==='Laukiama');localStorage.setItem(KM,JSON.stringify(l));syncServerState(true);syncServerState(true);let hid=JSON.parse(localStorage.getItem('hid_ai')||'[]');AI.bets.forEach(b=>{if(b.st!=='Laukiama'&&!hid.includes(b.id))hid.push(b.id)});localStorage.setItem('hid_ai',JSON.stringify(hid));rM()}
function togH(){let e=document.getElementById('hBox');e.style.display=e.style.display==='none'?'block':'none'}
function togMain(){let e=document.getElementById('mainTblWrap'),ic=document.getElementById('togMainIcon');if(e.style.display==='none'){e.style.display='block';if(ic)ic.innerHTML='&#9660; Suskleisti';}else{e.style.display='none';if(ic)ic.innerHTML='&#9654; I&#353;skleisti ('+matchCnt+')';}}
function placeTop3Combo(){
  
  let cards=document.querySelectorAll('.top3-item');
  if(cards.length<2)return;
  let names=[],picks=[],odd=1.0,dt=cards[0].dataset.dt||'';
  cards.forEach(c=>{names.push(c.dataset.m);picks.push(c.dataset.p);odd*=parseFloat(c.dataset.o||'1.5');});
  odd=+odd.toFixed(2);
  let s=parseFloat(prompt('Dienos Kuponas ('+names.length+'x @'+odd+'). Iveskite suma EUR:','20')||'0');
  if(!s||s<=0)return;
  let l=JSON.parse(localStorage.getItem(KM)||'[]');
  l.unshift({id:'m_'+Date.now(),d:dt,m:names.join(' + '),p:'⚡ DIENOS KUPONAS ('+names.length+'x): '+picks.join(' + '),o:odd,s:s,w:+(s*odd).toFixed(2),st:'Laukiama',rt:'Laukiama...'});
  localStorage.setItem(KM,JSON.stringify(l));syncServerState(true);syncServerState(true);
  rM();
}
function placeBetBtn(btn){placeBet(btn.dataset.m,btn.dataset.p,parseFloat(btn.dataset.o),btn.dataset.d,btn.dataset.i)}
function placeBet(m,p,o,d,i){
  if(!isA())return;
  let inp=document.getElementById(i),s=parseFloat(inp?inp.value:0);
  if(!s||s<=0)return;
  let l=JSON.parse(localStorage.getItem(KM)||'[]');
  l.unshift({id:'m_'+Date.now(),d:d,m:String(m).split('|').pop().trim(),p:p,o:o,s:s,w:+(s*o).toFixed(2),st:'Laukiama',rt:'Laukiama...'});
  localStorage.setItem(KM,JSON.stringify(l));syncServerState(true);syncServerState(true);
  if(inp)inp.value='';
  rM();
}
function settleLocalBets(){
  let l=JSON.parse(localStorage.getItem(KM)||'[]'),chg=false,rmap={};
  document.querySelectorAll('table.mt tbody tr').forEach(r=>{
    let tds=r.querySelectorAll('td');
    if(tds.length>=9){
      let mn=tds[3].innerText.replace(/^LIVE\s*/,'').replace(/^[⚽🏀]\s*/,'').trim(),res=tds[8].innerText.trim();
      rmap[mn]=res;
    }
  });
  l.forEach(x=>{
    if(x.st==='Laukiama'&&rmap[x.m]){
      let res=rmap[x.m];
      if(res.includes('LIVE')){x.rt=res;chg=true;}
      else if(res.includes(':')&&(res.includes('\u2705')||res.includes('\u274c'))){
        let pts=res.split('(')[0].trim().split(':'),hg=parseInt(pts[0],10),ag=parseInt(pts[1],10),pk=String(x.p),won=false;
        if(pk.includes('OVER 2.5'))won=(hg+ag)>=3;
        else if(pk.includes('UNDER 2.5'))won=(hg+ag)<=2;
        else if(pk.includes('BTTS: TAIP'))won=(hg>0&&ag>0);
        else if(pk.includes('BTTS: NE'))won=(hg===0||ag===0);
        else if(pk.includes('1X'))won=hg>=ag;
        else if(pk.includes('X2'))won=ag>=hg;
        else if(pk.includes('X -'))won=hg===ag;
        else if(pk.includes('1 -'))won=hg>ag;
        else if(pk.includes('2 -'))won=ag>hg;
        x.st=won?'Laimeta':'Pralaimeta';
        x.rt=won?(hg+':'+ag+' (\u2705 +'+Number(x.w).toFixed(2)+' \u20ac)'):(hg+':'+ag+' (\u274c -'+Number(x.s).toFixed(2)+' \u20ac)');
        chg=true;
      }
    }
  });
  if(chg)localStorage.setItem(KM,JSON.stringify(l));syncServerState(true);syncServerState(true);
  return l;
}
function rM(){
  let l=settleLocalBets(),hid=JSON.parse(localStorage.getItem('hid_ai')||'[]'),nowSec=Date.now()/1000;
  let isFresh=x=>{
    if(x.st==='Laukiama')return true;
    let t0=Date.parse(String(x.d||'').replace(' ','T'));
    if(!isNaN(t0)&&(Date.now()-t0)>14400000)return false;
    if(x.settled_ts)return (nowSec-Number(x.settled_ts))<3600;
    return true;
  };
  let a=[...AI.bets.filter(b=>!hid.includes(b.id)&&isFresh(b)),...l.filter(isFresh)];
  if(betView==='ACT')a=a.filter(x=>x.st==='Laukiama');
  else if(betView==='CO')a=a.filter(x=>x.st==='Cashout');
  let ip=a.filter(x=>x.st==='Laukiama').reduce((s,x)=>s+Number(x.s),0);
  let lDelta=l.reduce((d,x)=>x.st==='Laukiama'?d-Number(x.s):(x.st==='Laimeta'?d+(Number(x.w)-Number(x.s)):d-Number(x.s)),0);
  let bk=+(Number(AI.bankroll)+lDelta).toFixed(2);
  document.getElementById('bankVal').innerText=bk.toFixed(2)+' \u20ac';
  document.getElementById('inPlayVal').innerText=ip.toFixed(2)+' \u20ac';
  let bx=document.getElementById('myBetsBox'),bd=document.getElementById('myBetsBody');
  if(!a.length){bx.style.display='none';return;}
  bx.style.display='block';bd.innerHTML='';
  a.forEach(x=>{
    let tr=document.createElement('tr');
    if((String(x.m).includes('PERKEISTA')||String(x.rt).includes('PERKEISTA'))&&x.st==='Laukiama')tr.className='yellow-blink';
    else if(String(x.p).includes('RIZIKA')&&x.st==='Laukiama')tr.className='risky-glow';
    let winTxt=(x.st==='Cashout')?('Cashout: '+Number(x.w).toFixed(2)+' \u20ac'):(Number(x.w).toFixed(2)+' \u20ac');
    if(x.st==='Cashout')tr.style.background='#0c1e38';
    [x.d,x.m,x.p,'@'+x.o,Number(x.s).toFixed(2)+' \u20ac',winTxt,x.rt].forEach(v=>{
      let td=document.createElement('td');td.style.padding='5px';td.textContent=v;tr.appendChild(td);
    });
    bd.appendChild(tr);
  });
  let totS=a.reduce((s,x)=>s+Number(x.s||0),0),totW=a.reduce((s,x)=>s+Number(x.w||0),0),wonW=a.filter(x=>x.st==='Laimeta').reduce((s,x)=>s+Number(x.w||0),0),coW=AI.bets.filter(x=>x.st==='Cashout').reduce((s,x)=>s+Number(x.w||0),0);
  let cv=document.getElementById('cashoutVal');if(cv)cv.innerText=coW.toFixed(2)+' \u20ac';
  let ftr=document.createElement('tr');ftr.style.background='#0f172a';ftr.style.fontWeight='bold';
  ftr.innerHTML='<td colspan="4" style="text-align:right;color:#94a3b8;padding:7px;">I\u0160 VISO PASTATYTA:</td><td style="color:#38bdf8;padding:7px;">'+totS.toFixed(2)+' \u20ac</td><td style="color:#4ade80;padding:7px;">'+totW.toFixed(2)+' \u20ac</td><td style="color:#e2e8f0;padding:7px;">I\u0161mok\u0117ta: '+wonW.toFixed(2)+' \u20ac | Cashout: '+coW.toFixed(2)+' \u20ac</td>';
  bd.appendChild(ftr);
}
function flt(t){
  tg=t;
  if(t==='ALL'){let fs=document.getElementById('fS'),fl=document.getElementById('fL'),sb=document.getElementById('sB');if(fs)fs.value='';if(fl)fl.value='';if(sb)sb.value='';}
  document.querySelectorAll('#filterBar button[data-tg]').forEach(b=>{
    b.style.outline=(b.dataset.tg===t)?'2px solid #38bdf8':'none';
    b.style.transform=(b.dataset.tg===t)?'scale(1.04)':'scale(1)';
  });
  let w=document.getElementById('mainTblWrap'),ic=document.getElementById('togMainIcon');
  if(w&&w.style.display==='none'){w.style.display='block';if(ic)ic.innerHTML='&#9660; Suskleisti';}
  apF();
}
function apF(){
  let s=document.getElementById('fS').value.toLowerCase(),l=document.getElementById('fL').value.toLowerCase(),q=document.getElementById('sB').value.toLowerCase();
  document.querySelectorAll('table.mt tbody tr').forEach(r=>{
    let tds=r.querySelectorAll('td'),t=r.innerText,lw=t.toLowerCase();
    let sp=tds.length>1?tds[1].innerText.toLowerCase():'';
    let riz=r.dataset.riz||'';
    let lg=tds.length>2?tds[2].innerText.toLowerCase():'';
    let mt=tds.length>3?tds[3].innerText.toLowerCase():'';
    let res=tds.length>8?tds[8].innerText:'';
    let okTag=(tg==='ALL')
      ||(tg==='FUTBOLAS'&&sp.includes('futbol'))
      ||(tg==='KREPSINIS'&&sp.includes('krep'))
      ||(tg==='AZIJA'&&(/afc|asia|china|cba|japan|korea|saudi|qatar|uae|india|thai|vietnam|australia|iran|iraq|jordan|uzbek/i.test(lg)||/\bal[- ]/i.test(mt)))
      ||(tg==='EUROLYGA'&&(lg.includes('eurolyg')||lg.includes('euroleague')))
      ||(tg==='UCL'&&lg.includes('uefa champions league'))
      ||(tg==='UEL'&&lg.includes('uefa europa league'))
      ||(tg==='UECL'&&lg.includes('uefa conference league'))
      ||(tg==='LIVE'&&(t.includes('LIVE')||res.includes('LIVE')))
      ||(tg==='NEXT3H'&&(()=>{let dtM=Date.parse(tds[0].innerText.trim().replace(' ','T'));let df=(dtM-Date.now())/60000;return !isNaN(df)&&df>=-15&&df<=180;})())
      ||(['GREEN','YELLOW','RED'].includes(tg)&&riz.startsWith(tg));
    let okS=!s||lg.includes(s)||mt.includes(s);
    let okL=!l||lg===l||lg.includes(l);
    let okQ=!q||lw.includes(q);
    r.style.display=(okTag&&okS&&okL&&okQ)?'':'none';
  });
}
setInterval(()=>{
  document.querySelectorAll('#myBetsBody td, table.mt td').forEach(td=>{
    if(td.innerText.includes('\U0001F534 LIVE (')){
      td.innerHTML=td.innerHTML.replace(/LIVE [(]([0-9]+)'[)]/,(m,min)=>{
        let n=parseInt(min,10);
        if(n<45||(n>=46&&n<90)||(n>=91&&n<120))n++;
        return "\U0001F534 LIVE ("+n+"')";
      });
    }
  });
},60000);
let secLeft=120;
setInterval(()=>{
  let d=new Date(),hh=String(d.getHours()).padStart(2,'0'),mm=String(d.getMinutes()).padStart(2,'0'),ss=String(d.getSeconds()).padStart(2,'0');
  secLeft--;
  if(secLeft<=0){secLeft=120;silentRefresh();}
  let cl=document.getElementById('liveClock');
  if(cl)cl.innerHTML='&#128994; LIVE &#8226; '+hh+':'+mm+':'+ss+' ('+secLeft+'s)';
},1000);
function silentRefresh(){
  if(document.activeElement&&document.activeElement.tagName==='INPUT')return;
  fetch(location.href.split('?')[0]+'?t='+Date.now()).then(r=>r.text()).then(htmlTxt=>{
    let doc=new DOMParser().parseFromString(htmlTxt,'text/html');
    let newWrap=doc.getElementById('mainTblWrap'),oldWrap=document.getElementById('mainTblWrap');
    if(newWrap&&oldWrap){
      let prevScores={};
      oldWrap.querySelectorAll('table.mt tbody tr').forEach(tr=>{let tds=tr.querySelectorAll('td');if(tds.length>=9)prevScores[tds[3].innerText.trim()]=tds[8].innerText.trim();});
      let wasDisp=oldWrap.style.display;oldWrap.innerHTML=newWrap.innerHTML;oldWrap.style.display=wasDisp;
      oldWrap.querySelectorAll('table.mt tbody tr').forEach(tr=>{
        let tds=tr.querySelectorAll('td');
        if(tds.length>=9){
          let k=tds[3].innerText.trim(),nv=tds[8].innerText.trim();
          if(prevScores[k]&&prevScores[k]!==nv&&nv.includes(':')){tr.classList.add('goal-flash');playBeep();setTimeout(()=>tr.classList.remove('goal-flash'),10000);}
        }
      });
    }
    let nt=doc.getElementById('todayPnlVal'),ot=document.getElementById('todayPnlVal');if(nt&&ot){ot.innerHTML=nt.innerHTML;ot.style.color=nt.style.color;}
    let nr=doc.getElementById('roiVal'),orv=document.getElementById('roiVal');if(nr&&orv){orv.innerHTML=nr.innerHTML;orv.style.color=nr.style.color;}
    let nmw=doc.getElementById('maxWinVal'),omw=document.getElementById('maxWinVal');if(nmw&&omw){omw.innerHTML=nmw.innerHTML;}
    let nup=doc.getElementById('userPortBox'),oup=document.getElementById('userPortBox');if(nup&&oup)oup.outerHTML=nup.outerHTML;
    let nt3=doc.getElementById('top3Box'),ot3=document.getElementById('top3Box');if(nt3&&ot3){ot3.innerHTML=nt3.innerHTML;}
    let nlb=doc.querySelector('button[data-tg="LIVE"]'),olb=document.querySelector('button[data-tg="LIVE"]');if(nlb&&olb){olb.innerHTML=nlb.innerHTML;}
    let nh=doc.getElementById('hBox'),oh=document.getElementById('hBox');
    if(nh&&oh){oh.innerHTML=nh.innerHTML;if(activeHistDay!=='ALL'){let b=oh.querySelector('.day-btn[data-day="'+activeHistDay+'"]');filterHistDay(activeHistDay,b);}}
    let nb=doc.getElementById('histBtn'),ob=document.getElementById('histBtn');
    if(nb&&ob)ob.innerHTML=nb.innerHTML;
    let nm=doc.getElementById('mainHdr'),om=document.getElementById('mainHdr');
    if(nm&&om)om.innerHTML=nm.innerHTML;
    let bv=doc.getElementById('bankVal'),obv=document.getElementById('bankVal');
    if(bv&&obv)obv.innerHTML=bv.innerHTML;
    let iv=doc.getElementById('inPlayVal'),oiv=document.getElementById('inPlayVal');
    if(iv&&oiv)oiv.innerHTML=iv.innerHTML;
    let ad=doc.getElementById('aiData');
    if(ad){try{AI=JSON.parse(ad.textContent);rM();}catch(e){}}
    applyPins();apA();apF();let mm=document.getElementById('matchModal');if(mm&&mm.style.display==='flex'&&activeModalKey){let ftr=Array.from(document.querySelectorAll('table.mt tbody tr')).find(r=>r.querySelector('td[data-mkey]')&&r.querySelector('td[data-mkey]').dataset.mkey===activeModalKey);if(ftr)renderMatchModal(ftr);}
  }).catch(()=>{location.reload();});
}
let sndOn=localStorage.getItem('bot_snd')==='1';
function updateSndBtn(){let b=document.getElementById('sndBtn');if(b){b.innerHTML=sndOn?'&#128276; Garsas: &#302;J.':'&#128263; Garsas';b.style.color=sndOn?'#4ade80':'#94a3b8';}}
function toggleSound(){sndOn=!sndOn;localStorage.setItem('bot_snd',sndOn?'1':'0');updateSndBtn();if(sndOn)playBeep();}
function playBeep(){if(!sndOn)return;try{let ctx=new (window.AudioContext||window.webkitAudioContext)(),o=ctx.createOscillator(),g=ctx.createGain();o.type='sine';o.frequency.value=880;g.gain.value=0.08;o.connect(g);g.connect(ctx.destination);o.start();o.stop(ctx.currentTime+0.16);}catch(e){}}
function togglePin(ev,el){
  ev.stopPropagation();
  let td=el.closest('td'),k=td?td.dataset.mkey:'';if(!k)return;
  let pins=JSON.parse(localStorage.getItem('pin_m')||'[]');
  if(pins.includes(k))pins=pins.filter(x=>x!==k);else pins.push(k);
  localStorage.setItem('pin_m',JSON.stringify(pins));syncServerState(true);
  applyPins();
}
function applyPins(){
  let pins=JSON.parse(localStorage.getItem('pin_m')||'[]');
  let tb=document.querySelector('table.mt tbody');if(!tb)return;
  let rows=Array.from(tb.querySelectorAll('tr'));
  rows.forEach(tr=>{
    let td=tr.querySelector('td[data-mkey]'),st=tr.querySelector('.pin-star');
    if(!td||!st)return;
    let isP=pins.includes(td.dataset.mkey);
    st.innerHTML=isP?'&#11088;':'&#9734;';
    st.style.color=isP?'#facc15':'#64748b';
    tr.style.boxShadow=isP?'inset 3px 0 0 #facc15':'none';
    if(isP)tb.prepend(tr);
  });
}
function exportHistCSV(){
  let csv=[];
  document.querySelectorAll('#hBox table tr').forEach(tr=>{
    if(tr.style.display==='none')return;
    let cols=Array.from(tr.querySelectorAll('th,td')).map(c=>'"'+c.innerText.replace(/"/g,'""').trim()+'"');
    if(cols.length)csv.push(cols.join(','));
  });
  let blob=new Blob(["\uFEFF"+csv.join("\n")],{type:'text/csv;charset=utf-8;'});
  let a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='ai_statymu_istorija.csv';a.click();
}
function applyTheme(){let lm=localStorage.getItem('bot_light')==='1';document.body.classList.toggle('light-mode',lm);let b=document.getElementById('thmBtn');if(b)b.innerHTML=lm?'&#127769; Tamsi':'&#9728;&#65039; &#352;viesi';}
function toggleTheme(){localStorage.setItem('bot_light',localStorage.getItem('bot_light')==='1'?'0':'1');applyTheme();}
document.addEventListener('click',function(e){
  let th=e.target.closest('table.mt th');
  if(!th)return;
  let idx=Array.from(th.parentNode.children).indexOf(th);
  let tb=th.closest('table').querySelector('tbody');
  if(!tb)return;
  let asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
  let rows=Array.from(tb.querySelectorAll('tr'));
  rows.sort((a,b)=>{
    let av=a.children[idx]?a.children[idx].innerText.replace(/[@%]/g,'').trim():'';
    let bv=b.children[idx]?b.children[idx].innerText.replace(/[@%]/g,'').trim():'';
    let an=parseFloat(av),bn=parseFloat(bv);
    if(!isNaN(an)&&!isNaN(bn))return asc?(an-bn):(bn-an);
    return asc?av.localeCompare(bv):bv.localeCompare(av);
  });
  rows.forEach(r=>tb.appendChild(r));
  applyPins();
});
applyTheme();
async function vpsCtrl(act){
  try{
    if(act==='refresh_now'){let b=document.getElementById('vpsScanBtn');if(b)b.innerHTML='&#9203; Skenuoja...';}
    let r=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:act})});
    if(r.ok){
      let d=await r.json();
      if(act==='toggle_pause'){let pb=document.getElementById('vpsPauseBtn');if(pb){pb.innerHTML=d.paused?'&#9654;&#65039; Statymai: PAUZ&#278;':'&#9208;&#65039; Statymai: &#302;J.';pb.style.color=d.paused?'#f87171':'#fde047';}}
      if(act==='refresh_now'){setTimeout(()=>{silentRefresh();let b=document.getElementById('vpsScanBtn');if(b)b.innerHTML='&#9889; Skenuoti';},7000);}
    }
  }catch(e){}
}
async function vpsSetBank(){
  let cur=document.getElementById('bankVal')?document.getElementById('bankVal').innerText.replace(/[^0-9.]/g,''):'500';
  let nv=prompt('Iveskite nauja BANKROLL suma (EUR):',cur);
  if(!nv||isNaN(parseFloat(nv)))return;
  await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'set_bankroll',value:parseFloat(nv)})});
  setTimeout(()=>silentRefresh(),5000);
}
async function syncServerState(save){
  try{
    if(save){
      await fetch('/api/state',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pins:JSON.parse(localStorage.getItem('pin_m')||'[]'),manual_bets:JSON.parse(localStorage.getItem(KM)||'[]')})});
    }else{
      let r=await fetch('/api/state?_='+Date.now());
      if(r.ok){
        let d=await r.json();
        if(Array.isArray(d.pins))localStorage.setItem('pin_m',JSON.stringify(d.pins));
        if(Array.isArray(d.manual_bets))localStorage.setItem(KM,JSON.stringify(d.manual_bets));
        let pb=document.getElementById('vpsPauseBtn');
        if(pb&&typeof d.paused==='boolean'){pb.innerHTML=d.paused?'&#9654;&#65039; Statymai: PAUZ&#278;':'&#9208;&#65039; Statymai: &#302;J.';pb.style.color=d.paused?'#f87171':'#fde047';}
        applyPins();rM();
      }
    }
  }catch(e){}
}
syncServerState(false);
updateSndBtn();applyPins();
rM();apA();
</script><div id="chartTip" style="display:none;position:fixed;z-index:99999;background:#ffffff;color:#0f172a;border:1px solid #cbd5e1;border-radius:10px;padding:10px 13px;box-shadow:0 12px 28px rgba(0,0,0,0.45);font-size:12px;line-height:1.45;pointer-events:none;min-width:210px;max-width:290px"></div>
<script>
function showTip(evt,el){
  let tip=document.getElementById('chartTip');if(!tip)return;
  let d=el.dataset;
  let dClr=Number(d.delta)>=0?'#16a34a':'#dc2626';
  let bClr=Number(d.bal)>=0?'#16a34a':'#dc2626';
  let dayClr=Number(d.dayv)>=0?'#16a34a':'#dc2626';
  tip.innerHTML='<div style="font-size:10.5px;color:#64748b;font-weight:700;margin-bottom:2px">'+d.dt+'</div>'
    +'<div style="font-weight:800;color:#0f172a;font-size:12.5px;margin-bottom:4px">'+d.match+'</div>'
    +'<div style="color:#334155;font-size:12.5px;margin-bottom:6px;padding-bottom:5px;border-bottom:1px solid #e2e8f0">'+d.pick+'</div>'
    +'<div style="display:flex;justify-content:space-between"><span>Statymo pokytis:</span><b style="color:'+dClr+'">'+(Number(d.delta)>=0?'+':'')+Number(d.delta).toFixed(2)+' &#8364;</b></div>'
    +'<div style="display:flex;justify-content:space-between"><span>Tos dienos (+/-):</span><b style="color:'+dayClr+'">'+(Number(d.dayv)>=0?'+':'')+Number(d.dayv).toFixed(2)+' &#8364;</b></div>'
    +'<div style="display:flex;justify-content:space-between;margin-top:3px;padding-top:3px;border-top:1px dashed #cbd5e1"><span>Bendras balansas:</span><b style="color:'+bClr+'">'+(Number(d.bal)>=0?'+':'')+Number(d.bal).toFixed(2)+' &#8364;</b></div>';
  tip.style.display='block';
  moveTip(evt);
}
function moveTip(evt){
  let tip=document.getElementById('chartTip');if(!tip||tip.style.display==='none')return;
  let x=evt.clientX+14,y=evt.clientY-16;
  if(x+260>window.innerWidth)x=evt.clientX-250;
  if(y+150>window.innerHeight)y=evt.clientY-140;
  tip.style.left=Math.max(8,x)+'px';tip.style.top=Math.max(8,y)+'px';
}
let activeHistDay="ALL";
function filterHistDay(dayStr,btn){
  activeHistDay=dayStr;
  document.querySelectorAll('.day-btn').forEach(b=>{b.style.outline='none';b.style.borderColor='#334155';});
  if(btn){btn.style.outline='2px solid #38bdf8';btn.style.borderColor='#38bdf8';}
  let w=0,l=0,net=0,stk=0;
  document.querySelectorAll('#histBody tr').forEach(tr=>{
    let tds=tr.querySelectorAll('td');
    if(!tds.length)return;
    let dt=tds[0].innerText.trim(),sp=tds[3].innerText,rt=tds[4].innerText,st=tds[5].innerText;
    let show=(dayStr==='ALL')||dt.startsWith(dayStr);
    tr.style.display=show?'':'none';
    if(show){
      let mStk=sp.match(/\|\s*([0-9.]+)\s*EUR/i);
      let sVal=mStk?parseFloat(mStk[1]):0;
      if(st.includes('CASHOUT')){
        stk+=sVal;
        let mDiff=rt.match(/([+-][0-9.]+)\s*\u20ac/);
        if(mDiff)net+=parseFloat(mDiff[1]);
      }else if(st.includes('PRALAIM')){
        l++;stk+=sVal;net-=sVal;
      }else if(st.includes('LAIM')){
        w++;stk+=sVal;
        let mWin=rt.match(/\+([0-9.]+)/);
        let wVal=mWin?parseFloat(mWin[1]):sVal;
        net+=(wVal-sVal);
      }
    }
  });
  let hs=document.getElementById('histSum');
  if(hs){
    let pct=stk>0?(net/stk*100):0;
    let clr=net>0?'#4ade80':(net<0?'#f87171':'#94a3b8');
    let title=dayStr==='ALL'?'&#128200; Bendra Istorija:':'&#128197; '+dayStr+' Istorija:';
    hs.innerHTML=title+' <span style="color:#38bdf8">'+w+'W / '+l+'L</span> &nbsp;|&nbsp; Balansas: <span style="color:'+clr+'">'+(net>=0?'+':'')+net.toFixed(2)+' &#8364; ('+(pct>=0?'+':'')+pct.toFixed(1)+'%)</span> &nbsp;|&nbsp; <span style="color:#94a3b8;font-size:11.5px">Apyvarta: '+stk.toFixed(2)+' &#8364;</span>';
  }
}
function hideTip(){let tip=document.getElementById('chartTip');if(tip)tip.style.display='none';}
</script>
<div id="matchModal" onclick="if(event.target===this)this.style.display='none'" style="display:none;position:fixed;inset:0;background:rgba(2,6,23,0.82);z-index:99998;align-items:center;justify-content:center;padding:16px">
  <div style="background:#0d121c;border:1px solid #334155;border-radius:14px;padding:20px;max-width:420px;width:100%;box-shadow:0 24px 60px rgba(0,0,0,0.75)">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
      <span id="mModLg" style="font-size:11px;color:#38bdf8;font-weight:700;text-transform:uppercase"></span>
      <button onclick="document.getElementById('matchModal').style.display='none'" style="padding:3px 8px;background:#1e293b">&#10005;</button>
    </div>
    <h3 id="mModTitle" style="margin:0 0 6px;color:#f8fafc;font-size:16px"></h3>
    <div id="mModDt" style="color:#94a3b8;font-size:12px;margin-bottom:14px"></div>
    <div id="mModBody" style="background:#080c14;border:1px solid #1e293b;border-radius:10px;padding:12px;font-size:12.5px;line-height:1.7"></div>
  </div>
</div>
<script>
document.addEventListener('click',function(e){
  if(e.target.closest('button,input,select,a,.pin-star,.slip-add'))return;
  let tr=e.target.closest('table.mt tbody tr');
  if(!tr)return;
  let tds=tr.querySelectorAll('td');
  if(tds.length<9)return;
  document.getElementById('mModLg').innerText=tds[1].innerText+' • '+tds[2].innerText;
  document.getElementById('mModTitle').innerText=tds[3].innerText;
  document.getElementById('mModDt').innerText='Laikas (LT): '+tds[0].innerText+' | Rizika: '+(tr.dataset.riz||'');
  document.getElementById('mModBody').innerHTML=
    '<div><b>AI Statymas:</b> <span style="color:#4ade80">'+tds[4].innerText+'</span></div>'
    +'<div><b>Koeficientas:</b> <span style="color:#38bdf8">'+tds[5].innerText+'</span> &nbsp;|&nbsp; <b>Tikimybė:</b> '+tds[6].innerText+'</div>'
    +'<div><b>Over / Under:</b> '+tds[7].innerText+'</div>'
    +'<div><b>Būsena / Rezultatas:</b> '+tds[8].innerText+'</div>'
    +'<div style="margin-top:8px;padding-top:8px;border-top:1px solid #1e293b;color:#93c5fd;font-size:11.5px">&#129504; <b>AI Verdiktas:</b> '
    +(parseFloat(tds[6].innerText)>=65?'Aukšto patikimumo pasirinkimas su stipriu statistiniu pranašumu.':'Subalansuotas vertės statymas pagal rinkos koeficientus.')+'</div>';
  document.getElementById('matchModal').style.display='flex';
});
</script>
<button id="topBtn" onclick="window.scrollTo({top:0,behavior:'smooth'})" style="display:none;position:fixed;right:18px;bottom:18px;z-index:9990;background:#2563eb;color:#fff;border:none;border-radius:999px;padding:9px 14px;box-shadow:0 8px 20px rgba(0,0,0,0.5);font-size:12px">&#11014;&#65039; &#302; vir&#353;&#371;</button>
<script>window.addEventListener('scroll',()=>{let b=document.getElementById('topBtn');if(b)b.style.display=window.scrollY>320?'block':'none';});</script>
</body></html>"""


def run_cycle(opened):
    global LAST_GIT_PUSH
    today_str = datetime.now(LT_TZ).strftime("%Y-%m-%d")
    kor_m, ai_txt = load_history_stats()
    sm_l, o_map, games_365, sdb_l, ol_l, sofa_evs, basket_evs, espn_evs = fetch_all_sources(today_str)

    raw_rows, seen = [], set()

    for g in games_365:
        gid = f"g365_{g.get('id')}"
        if gid in seen:
            continue
        seen.add(gid)
        hc = g.get("homeCompetitor", {}).get("name", "")
        ac = g.get("awayCompetitor", {}).get("name", "")
        if not hc or not ac:
            continue
        st_g = g.get("statusGroup", 2)
        st = "in" if st_g == 3 else ("post" if st_g == 4 else "pre")
        hs = max(0, int(g.get("homeCompetitor", {}).get("score", 0) or 0))
        as_ = max(0, int(g.get("awayCompetitor", {}).get("score", 0) or 0))
        gt_str = to_lt_dt(g.get("startTime"), today_str + " 19:00")
        raw_rows.append(analyze_match(hc, ac, g.get("competitionDisplayName", "World Football"), st, hs, as_, str(g.get("gameTimeDisplay", "LIVE")), gt_str, sm_l, o_map, kor_m))

    for ev in sofa_evs:
        try:
            eid = f"sofa_{ev.get('id')}"
            if eid in seen:
                continue
            seen.add(eid)
            stt = ev.get("status", {}).get("type", "")
            if stt not in ("notstarted", "inprogress", "finished"):
                continue
            st = "in" if stt == "inprogress" else ("post" if stt == "finished" else "pre")
            tr = ev.get("tournament", {})
            lp = f"{tr.get('category', {}).get('name', '')} {tr.get('name', '')}".strip()
            ts = ev.get("startTimestamp", 0)
            mdt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(LT_TZ).strftime("%Y-%m-%d %H:%M") if ts else today_str + " 19:00"
            raw_rows.append(analyze_match(
                ev["homeTeam"]["name"], ev["awayTeam"]["name"], lp, st,
                int(ev.get("homeScore", {}).get("current", 0) or 0),
                int(ev.get("awayScore", {}).get("current", 0) or 0),
                str(ev.get("status", {}).get("description", "LIVE")), mdt, sm_l, o_map, kor_m
            ))
        except Exception:
            pass

    # Krepšinis (SofaScore Basketball API)
    for ev in basket_evs:
        try:
            eid = f"basket_{ev.get('id')}"
            if eid in seen:
                continue
            seen.add(eid)
            stt = ev.get("status", {}).get("type", "")
            if stt not in ("notstarted", "inprogress", "finished"):
                continue
            st = "in" if stt == "inprogress" else ("post" if stt == "finished" else "pre")
            tr = ev.get("tournament", {})
            lp = f"{tr.get('category', {}).get('name', '')} {tr.get('name', '')}".strip()
            ts = ev.get("startTimestamp", 0)
            mdt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(LT_TZ).strftime("%Y-%m-%d %H:%M") if ts else today_str + " 19:00"
            raw_rows.append(analyze_match(
                ev["homeTeam"]["name"], ev["awayTeam"]["name"], lp, st,
                int(ev.get("homeScore", {}).get("current", 0) or 0),
                int(ev.get("awayScore", {}).get("current", 0) or 0),
                str(ev.get("status", {}).get("description", "LIVE")), mdt, sm_l, o_map, kor_m, sport="Basketball"
            ))
        except Exception:
            pass

    # Eurolyga: šios savaitės rungtynes (rodyti), kitų savaitių – eilėje (ne rodyti dar)
    eu_date = today_str
    eu_queue = []
    try:
        eu_evs, eu_date = fetch_euroleague_week(today_str, 0)
        for ev in eu_evs:
            try:
                t_name = str(ev.get("tournament", {}).get("name", "")) + " " + str(ev.get("tournament", {}).get("uniqueTournament", {}).get("name", ""))
                if "euroleague" not in t_name.lower() and "eurolyga" not in t_name.lower():
                    continue
                eid = f"eu_{ev.get('id')}"
                if eid in seen:
                    continue
                seen.add(eid)
                stt = ev.get("status", {}).get("type", "")
                if stt not in ("notstarted", "inprogress", "finished"):
                    continue
                st = "in" if stt == "inprogress" else ("post" if stt == "finished" else "pre")
                ts = ev.get("startTimestamp", 0)
                mdt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(LT_TZ).strftime("%Y-%m-%d %H:%M") if ts else today_str + " 19:00"
                raw_rows.append(analyze_match(
                    ev["homeTeam"]["name"], ev["awayTeam"]["name"], "Eurolyga", st,
                    int(ev.get("homeScore", {}).get("current", 0) or 0),
                    int(ev.get("awayScore", {}).get("current", 0) or 0),
                    str(ev.get("status", {}).get("description", "LIVE")), mdt, sm_l, o_map, kor_m, sport="Basketball"
                ))
            except Exception:
                pass
        # Eilės savaitės (1 ir 2 savaitės į priekį) – surinkti bet ne rodyti dar
        for off in (1, 2):
            evs, d = fetch_euroleague_week(today_str, off)
            eu_queue.append({"week": off, "date": d, "count": len(evs)})
    except Exception:
        pass
    try:
        with open(EUROLEAGUE_QUEUE_FILE, "w", encoding="utf-8") as f:
            json.dump({"this_week_date": eu_date, "queued": eu_queue}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    for fdm in fetch_footballdata_io(today_str):
        try:
            fid = f"fdio_{fdm.get('match_id', fdm.get('id', ''))}"
            if not fid or fid in seen:
                continue
            seen.add(fid)
            hn = fdm.get("home_team", {}).get("team_name") or fdm.get("home_team", {}).get("name", "")
            an = fdm.get("away_team", {}).get("team_name") or fdm.get("away_team", {}).get("name", "")
            if not hn or not an:
                continue
            sr = str(fdm.get("status", "")).lower()
            st = "post" if sr in ("complete", "finished", "ft", "aet", "pen") else ("in" if sr in ("live", "in_play", "inplay", "ht", "1h", "2h") else "pre")
            sc = fdm.get("score") or {}
            lg = fdm.get("league", {}).get("league_name") or fdm.get("league", {}).get("name") or "Footballdata.io"
            dt_val = fdm.get("date") or fdm.get("starting_at") or fdm.get("kickoff")
            raw_rows.append(analyze_match(hn, an, lg, st, int(sc.get("home", 0) or 0), int(sc.get("away", 0) or 0), str(fdm.get("minute") or "LIVE"), to_lt_dt(dt_val, today_str + " 19:00"), sm_l, o_map, kor_m))
        except Exception:
            pass

    for ev in espn_evs:
        try:
            eid = f"espn_{ev.get('id')}"
            if eid in seen:
                continue
            seen.add(eid)
            comp = (ev.get("competitions") or [{}])[0]
            tms = comp.get("competitors", [])
            if len(tms) < 2:
                continue
            hm = next((t for t in tms if t.get("homeAway") == "home"), tms[0])
            aw = next((t for t in tms if t.get("homeAway") == "away"), tms[1])
            stt = ev.get("status", {}).get("type", {}).get("state", "pre")
            clk = ev.get("status", {}).get("displayClock", "LIVE")
            lg_name = ev.get("season", {}).get("slug", "").replace("-", " ").title() or comp.get("type", {}).get("text", "Football")
            mdt = to_lt_dt(ev.get("date"), today_str + " 20:00")
            raw_rows.append(analyze_match(
                hm["team"]["displayName"], aw["team"]["displayName"], lg_name, stt,
                int(hm.get("score", 0) or 0), int(aw.get("score", 0) or 0), clk, mdt, sm_l, o_map, kor_m
            ))
        except Exception:
            pass

    for ev in sdb_l:
        try:
            did = f"sdb_{ev.get('idEvent')}"
            if did in seen:
                continue
            seen.add(did)
            hs, as_ = ev.get("intHomeScore"), ev.get("intAwayScore")
            st = "post" if (hs not in (None, "") and as_ not in (None, "")) else "pre"
            dt_raw = ev.get("strTimestamp") or f"{ev.get('dateEvent', today_str)}T{str(ev.get('strTime', '19:00:00'))[:8]}Z"
            raw_rows.append(analyze_match(
                ev["strHomeTeam"], ev["strAwayTeam"],
                f"{ev.get('strCountry', '')} {ev.get('strLeague', '')}".strip(),
                st, int(hs or 0), int(as_ or 0), "FT", to_lt_dt(dt_raw, today_str + " 19:00"), sm_l, o_map, kor_m
            ))
        except Exception:
            pass

    for m in ol_l:
        try:
            oid = f"ol_{m.get('matchID')}"
            if oid in seen:
                continue
            seen.add(oid)
            t1 = m.get("team1", {}).get("teamName", "")
            t2 = m.get("team2", {}).get("teamName", "")
            if not t1 or not t2:
                continue
            mdt = to_lt_dt(m.get("matchDateTimeUTC") or m.get("matchDateTime"), "")
            if not mdt.startswith(today_str):
                continue
            fin = bool(m.get("matchIsFinished"))
            res_list = m.get("matchResults") or []
            hs, as_ = 0, 0
            if res_list:
                last_res = res_list[-1]
                hs = int(last_res.get("pointsTeam1", 0) or 0)
                as_ = int(last_res.get("pointsTeam2", 0) or 0)
            st = "post" if fin else ("in" if res_list else "pre")
            raw_rows.append(analyze_match(t1, t2, m.get("leagueName", "Germany Bundesliga"), st, hs, as_, "LIVE", mdt, sm_l, o_map, kor_m))
        except Exception:
            pass

    for dt_e, h_e, a_e in [
        ("2026-12-10 19:45", "Fenerbahce", "Anadolu Efes"),
        ("2026-12-10 20:00", "Zalgiris Kaunas", "Baskonia"),
        ("2026-12-10 20:45", "Hapoel Tel Aviv", "ASVEL Lyon-Villeurbanne"),
        ("2026-12-10 21:30", "Valencia Basket", "Crvena Zvezda"),
        ("2026-12-10 21:30", "Olimpia Milano", "Bayern Munich"),
        ("2026-12-10 21:45", "Paris Basketball", "Real Madrid"),
        ("2026-12-11 18:00", "Dubai Basketball", "Besiktas"),
        ("2026-12-11 21:15", "Panathinaikos", "Olympiacos"),
        ("2026-12-11 21:30", "Virtus Bologna", "Maccabi Tel Aviv"),
        ("2026-12-11 21:45", "Partizan Belgrade", "Barcelona"),
    ]:
        raw_rows.append(analyze_match(h_e, a_e, "Eurolyga (16 Turas)", "pre", 0, 0, "16 Turas", dt_e, sm_l, o_map, kor_m, sport="Basketball"))

    uefa_fixtures = [
        ("2026-12-08 19:45", "UEFA Champions League", "Viking", "Feyenoord"),
        ("2026-12-08 19:45", "UEFA Champions League", "Villarreal", "Sabah FK"),
        ("2026-12-08 22:00", "UEFA Champions League", "AEK Athens", "Galatasaray"),
        ("2026-12-08 22:00", "UEFA Champions League", "AS Roma", "Sporting CP"),
        ("2026-12-08 22:00", "UEFA Champions League", "Aston Villa", "Paris Saint-Germain"),
        ("2026-12-08 22:00", "UEFA Champions League", "Barcelona", "Manchester City"),
        ("2026-12-08 22:00", "UEFA Champions League", "Bayern Munchen", "Slavia Praha"),
        ("2026-12-08 22:00", "UEFA Champions League", "Manchester United", "RB Leipzig"),
        ("2026-12-08 22:00", "UEFA Champions League", "Napoli", "Club Brugge"),
        ("2026-12-09 19:45", "UEFA Champions League", "Real Betis", "Como"),
        ("2026-12-09 19:45", "UEFA Champions League", "Slovan Bratislava", "Shakhtar Donetsk"),
        ("2026-12-09 22:00", "UEFA Champions League", "Arsenal", "Real Madrid"),
        ("2026-12-09 22:00", "UEFA Champions League", "Borussia Dortmund", "Inter"),
        ("2026-12-09 22:00", "UEFA Champions League", "LASK", "Fenerbahce"),
        ("2026-12-09 22:00", "UEFA Champions League", "Liverpool", "FC Porto"),
        ("2026-12-09 22:00", "UEFA Champions League", "Lens", "Bodo/Glimt"),
        ("2026-12-09 22:00", "UEFA Champions League", "PSV Eindhoven", "Atletico Madrid"),
        ("2026-12-09 22:00", "UEFA Champions League", "VfB Stuttgart", "Lille"),
        ("2026-12-10 19:45", "UEFA Europa League", "Ararat-Armenia", "NEC Nijmegen"),
        ("2026-12-10 19:45", "UEFA Europa League", "Anderlecht", "Hoffenheim"),
        ("2026-12-10 19:45", "UEFA Europa League", "Marseille", "Celta Vigo"),
        ("2026-12-10 19:45", "UEFA Europa League", "Rennes", "Dinamo Zagreb"),
        ("2026-12-10 19:45", "UEFA Europa League", "Jagiellonia", "Crystal Palace"),
        ("2026-12-10 19:45", "UEFA Europa League", "NK Celje", "Olympiacos"),
        ("2026-12-10 19:45", "UEFA Europa League", "Hapoel Beer-Sheva", "Juventus"),
        ("2026-12-10 19:45", "UEFA Europa League", "Omonia Nicosia", "Celtic"),
        ("2026-12-10 19:45", "UEFA Europa League", "AZ Alkmaar", "Sturm Graz"),
        ("2026-12-10 22:00", "UEFA Europa League", "Real Sociedad", "Torreense"),
        ("2026-12-10 22:00", "UEFA Europa League", "Lyon", "Union Saint-Gilloise"),
        ("2026-12-10 22:00", "UEFA Europa League", "Red Bull Salzburg", "Sparta Praha"),
        ("2026-12-10 22:00", "UEFA Europa League", "Bayer Leverkusen", "Besiktas"),
        ("2026-12-10 22:00", "UEFA Europa League", "Benfica", "OFI Crete"),
        ("2026-12-10 22:00", "UEFA Europa League", "Levski Sofia", "Lillestrom"),
        ("2026-12-10 22:00", "UEFA Europa League", "Lech Poznan", "Ferencvaros"),
        ("2026-12-10 22:00", "UEFA Europa League", "Bournemouth", "Viktoria Plzen"),
        ("2026-12-10 22:00", "UEFA Europa League", "AC Milan", "Sunderland"),
        ("2026-12-10 17:30", "UEFA Conference League", "Kairat Almaty", "Universitatea Craiova"),
        ("2026-12-10 19:45", "UEFA Conference League", "FC Copenhagen", "Lugano"),
        ("2026-12-10 19:45", "UEFA Conference League", "Brann", "SC Braga"),
        ("2026-12-10 19:45", "UEFA Conference League", "Lincoln Red Imps", "Midtjylland"),
        ("2026-12-10 19:45", "UEFA Conference League", "Iberia 1999", "Crvena Zvezda"),
        ("2026-12-10 19:45", "UEFA Conference League", "KuPS Kuopio", "CSKA Sofia"),
        ("2026-12-10 19:45", "UEFA Conference League", "SC Freiburg", "Panathinaikos"),
        ("2026-12-10 19:45", "UEFA Conference League", "Trabzonspor", "Jablonec"),
        ("2026-12-10 19:45", "UEFA Conference League", "Getafe", "Inter Escaldes"),
        ("2026-12-10 19:45", "UEFA Conference League", "Riga FC", "Atalanta"),
        ("2026-12-10 22:00", "UEFA Conference League", "Brighton", "AS Monaco"),
        ("2026-12-10 22:00", "UEFA Conference League", "Hearts", "Borac Banja Luka"),
        ("2026-12-10 22:00", "UEFA Conference League", "FC Thun", "KAA Gent"),
        ("2026-12-10 22:00", "UEFA Conference League", "Sint-Truidense", "Ajax"),
        ("2026-12-10 22:00", "UEFA Conference League", "Aarhus GF", "Twente"),
        ("2026-12-10 22:00", "UEFA Conference League", "Egnatia", "FK Kauno Zalgiris"),
        ("2026-12-10 22:00", "UEFA Conference League", "Hajduk Split", "Nordsjaelland"),
        ("2026-12-10 22:00", "UEFA Conference League", "Mjallby AIF", "Pafos FC"),
    ]
    for u_dt, u_lg, u_h, u_a in uefa_fixtures:
        if u_dt[:10] < today_str:
            continue
        raw_rows.append(analyze_match(u_h, u_a, u_lg, "pre", 0, 0, "UEFA", u_dt, sm_l, o_map, kor_m, sport="Football"))

    sat_2026_12_12 = [
        ("2026-12-12 15:00", "LaLiga", "Levante", "Alaves"),
        ("2026-12-12 16:00", "Serie A", "Cagliari", "Venezia"),
        ("2026-12-12 16:30", "Bundesliga", "1. FC Koln", "RB Leipzig"),
        ("2026-12-12 16:30", "Bundesliga", "Borussia Dortmund", "Augsburg"),
        ("2026-12-12 16:30", "Bundesliga", "SC Paderborn 07", "SV Elversberg"),
        ("2026-12-12 16:30", "Bundesliga", "VfB Stuttgart", "Union Berlin"),
        ("2026-12-12 17:00", "Premier League", "Fulham", "Brentford"),
        ("2026-12-12 17:00", "Premier League", "Ipswich Town", "Newcastle United"),
        ("2026-12-12 17:00", "Premier League", "Liverpool", "Leeds United"),
        ("2026-12-12 17:15", "LaLiga", "Villarreal", "Rayo Vallecano"),
        ("2026-12-12 17:30", "Liga Portugal Betclic", "Estoril", "Santa Clara"),
        ("2026-12-12 18:15", "Ligue 1", "Paris Saint-Germain", "Paris FC"),
        ("2026-12-12 19:00", "Serie A", "Lecce", "Sassuolo"),
        ("2026-12-12 19:00", "FIFA Intercontinental Cup", "Palmeiras", "Mamelodi Sundowns"),
        ("2026-12-12 19:30", "Premier League", "Manchester City", "Chelsea"),
        ("2026-12-12 19:30", "LaLiga", "Malaga", "Barcelona"),
        ("2026-12-12 19:30", "Bundesliga", "Borussia Monchengladbach", "Eintracht Frankfurt"),
        ("2026-12-12 20:00", "Liga Portugal Betclic", "Maritimo", "Rio Ave"),
        ("2026-12-12 21:45", "Serie A", "Como", "Bologna"),
        ("2026-12-12 21:45", "Ligue 1", "Angers", "Strasbourg"),
        ("2026-12-12 21:45", "Ligue 1", "Le Havre", "Le Mans"),
        ("2026-12-12 21:45", "Ligue 1", "Nice", "Lens"),
        ("2026-12-12 21:45", "Ligue 1", "Brest", "Troyes"),
        ("2026-12-12 22:00", "LaLiga", "Real Betis", "Racing Club"),
        ("2026-12-12 22:30", "Liga Portugal Betclic", "Gil Vicente", "Sporting CP"),
    ]
    for s_dt, s_lg, s_h, s_a in sat_2026_12_12:
        if s_dt[:10] == today_str:
            raw_rows.append(analyze_match(s_h, s_a, s_lg, "pre", 0, 0, "TOP", s_dt, sm_l, o_map, kor_m, sport="Football"))

    # Deduplicate same match across multiple APIs (prefer LIVE/post and real odds)
    dedup = {}
    for r in raw_rows:
        key = match_key(r["Data (LT)"], r["_home"], r["_away"])
        prio = (2 if r["_status"] == "in" else (1 if r["_status"] == "post" else 0), 1 if r["_has_odds"] else 0)
        if key not in dedup or prio > dedup[key][0]:
            dedup[key] = (prio, r)

    rows = [v[1] for v in dedup.values()]
    print(f" -> Rasta is viso: {len(rows)} unikaliu macu!")
    if not rows:
        return opened

    df_all = pd.DataFrame(rows)
    ai_st = manage_bankroll(df_all)
    up_st = manage_user_portfolio(df_all)

    # Display filter: all today's matches + any currently LIVE match
    df = df_all[(df_all["Data (LT)"].str.startswith(today_str) & (df_all["Rezultatas"] != "Baigta")) | (df_all["_status"] == "in") | (df_all["Lyga"].str.contains("Eurolyga|Euroleague|Champions League|Europa League|Conference League", case=False, na=False))].copy()
    if df.empty:
        df = df_all.copy()

    df["_ord"] = df["_status"].map({"in": 0, "pre": 1, "post": 2}).fillna(1)
    df["_prob"] = pd.to_numeric(df["Tikimybe_%"], errors="coerce").fillna(0.0)
    df = df.sort_values(by=["_ord", "_prob"], ascending=[True, False]).reset_index(drop=True)
    df.index += 1

    # Svari, moderni pagrindine lentele (be pandas Styler CSS siuksliu)
    _, streak_badge_ui, hot_lgs_ui = get_streak_and_hot_leagues()
    m_rows_html = []
    for idx, r in df.iterrows():
        rz_cls = "risky-glow" if "RED" in str(r["Rizika"]) else ""
        row_bg = "#0c1829" if "GREEN" in str(r["Rizika"]) else ("#1a160e" if "YELLOW" in str(r["Rizika"]) else "#1f0e13")
        sp_ic = "🏀" if "Krep" in str(r["Sportas"]) else "⚽"
        m_title = html.escape(str(r["Rungtynes"]).replace("🔴 LIVE | ", ""))
        live_badge = "<span style='background:#dc2626;color:#fff;font-size:10px;padding:1px 5px;border-radius:4px;margin-right:5px;font-weight:700'>LIVE</span>" if "🔴 LIVE" in str(r["Rungtynes"]) else ""
        k_val = html.escape(str(r["Koeficientas"]))
        p_val = html.escape(str(r["Tikimybe_%"]))
        ou_val = html.escape(str(r["Over/Under 2.5"]))
        res_val = html.escape(str(r["Rezultatas"]))
        bet_cell = (
            f"<td class='adm-col' style='display:none'><div style='display:flex;gap:4px'>"
            f"<input id='i_{idx}' type='number' min='1' step='any' placeholder='€' style='width:52px'>"
            f"<button style='background:#2563eb;padding:4px 8px' data-m='{html.escape(str(r['Rungtynes']), quote=True)}' "
            f"data-p='{html.escape(str(r['Statymas']), quote=True)}' data-o='{k_val}' "
            f"data-d='{html.escape(str(r['Data (LT)']), quote=True)}' data-i='i_{idx}' "
            f"onclick='placeBetBtn(this)'>Statyti</button></div></td>"
        )
        m_rows_html.append(
            f"<tr class='{rz_cls}' data-riz='{html.escape(str(r['Rizika']), quote=True)}' style='background:{row_bg}'>"
            f"<td style='color:#94a3b8;white-space:nowrap'>{html.escape(str(r['Data (LT)']))}</td>"
            f"<td style='white-space:nowrap'>{html.escape(str(r['Sportas']))}</td>"
            f"<td style='color:#93c5fd'>{html.escape(str(r['Lyga']))}{" <span style='background:#713f12;color:#fde047;font-size:10px;padding:1px 5px;border-radius:4px;font-weight:700'>🏅 HOT</span>" if str(r['Lyga']) in hot_lgs_ui else ""}</td>"
            f"<td data-mkey='{m_title}'><span class='pin-star' onclick='togglePin(event,this)' style='cursor:pointer;font-size:14px;margin-right:5px;color:#64748b' title='Prisegti vir&#353;uje'>&#9734;</span>{live_badge}{sp_ic} <b style='color:#f8fafc'>{m_title}</b></td>"
            f"<td style='color:#4ade80;font-weight:600'>{html.escape(str(r['Statymas']))}</td>"
            f"<td style='color:#38bdf8;font-weight:700'>@{k_val}</td>"
            f"<td><div style='display:flex;align-items:center;gap:6px'><span>{p_val}%</span><div style='width:42px;height:5px;background:#1e293b;border-radius:3px;overflow:hidden'><div style='width:{min(100,float(p_val))}%;height:100%;background:{('#4ade80' if float(p_val)>=65 else ('#38bdf8' if float(p_val)>=55 else '#facc15'))}'></div></div></div></td>"
            f"<td style='color:#cbd5e1'>{ou_val}</td>"
            f"<td style='font-weight:600'>{res_val}</td>"
            f"</tr>"
        )

    main_table_html = (
        "<table class='mt'><thead><tr>"
        "<th>Data (LT)</th><th>Sportas</th><th>Lyga</th><th>Rungtynės</th>"
        "<th>AI Statymas</th><th>Koef.</th><th>Tikimybė</th><th>Over / Under</th>"
        "<th>Rezultatas</th>"
        "</tr></thead><tbody>" + "".join(m_rows_html) + "</tbody></table>"
    )

    bad_w = {"2026", "27", "round", "regular", "group", "league", "stage", "phase", "cup", "season", "of", "32", "16"}
    sal_set = set()
    for x in df["Lyga"]:
        for w in str(x).replace("(", " ").replace(")", " ").split():
            if len(w) > 2 and w.lower() not in bad_w and not w.isdigit():
                sal_set.add(w)
                break
    opt_s = "".join([f"<option value='{html.escape(x, quote=True)}'>{html.escape(x)}</option>" for x in sorted(sal_set, key=lambda v: v.lower())])
    opt_l = "".join([f"<option value='{html.escape(str(x), quote=True)}'>{html.escape(str(x))}</option>" for x in sorted(set(df["Lyga"]), key=lambda v: str(v).lower())])

    hist_map = {}
    if os.path.exists(HISTORY_FILE):
        try:
            old_df = pd.read_csv(HISTORY_FILE)
            for _, orow in old_df.iterrows():
                obm = str(orow.get("Rungtynes", "")).split("|")[-1].strip()
                okh = str(match_key(orow.get("Data_LT", ""), *(obm.split(" vs ") + ["", ""])[:2]))
                if obm:
                    hist_map[okh] = {
                        "Data_LT": str(orow.get("Data_LT", "")),
                        "Lyga": str(orow.get("Lyga", "AI Pick")),
                        "Rungtynes": obm,
                        "Spejimas_Kodas": str(orow.get("Spejimas_Kodas", "")),
                        "Tikras_Rezultatas": str(orow.get("Tikras_Rezultatas", "")),
                        "Statusas": str(orow.get("Statusas", "Laukiama")),
                    }
        except Exception:
            pass

    for b in ai_st.get("bets", []):
        bm = str(b.get("m", "")).split("|")[-1].strip()
        kh = str(match_key(b.get("d", ""), *(bm.split(" vs ") + ["", ""])[:2]))
        old_lg = hist_map.get(kh, {}).get("Lyga", "")
        lg_match = next((r["Lyga"] for _, r in df_all.iterrows() if strip_tags(r["Rungtynes"]).split("|")[-1].strip() == bm), old_lg or "AI Pick")
        hist_map[kh] = {
            "Data_LT": b.get("d", ""),
            "Lyga": lg_match,
            "Rungtynes": bm,
            "Spejimas_Kodas": f"{b.get('p', '')} (@{b.get('o', '')}) | {b.get('s', '')} EUR",
            "Tikras_Rezultatas": b.get("rt", ""),
            "Statusas": b.get("st", "Laukiama"),
        }
    hist_list = sorted(hist_map.values(), key=lambda x: str(x.get("Data_LT", "")), reverse=True)
    if hist_list:
        pd.DataFrame(hist_list).to_csv(HISTORY_FILE, index=False, encoding="utf-8-sig")

    h_rows, wc, lc = "", 0, 0
    for hr in hist_list:
        sv_st = hr["Statusas"]
        if sv_st == "Laimeta":
            wc += 1
            bg, bd = "#064e3b", "&#9989; LAIM&#278;JO"
        elif sv_st == "Cashout":
            bg, bd = "#1e3a8a", "&#128176; CASHOUT"
        elif sv_st == "Pralaimeta":
            lc += 1
            bg, bd = "#450a0a", "&#10060; PRALAIM&#278;JO"
        else:
            bg, bd = "#1e293b", "&#9203; LAUKIAMA"
        h_rows += (
            f"<tr style='background:{bg}'>"
            f"<td style='padding:5px'>{html.escape(str(hr['Data_LT']))}</td>"
            f"<td style='padding:5px'>{html.escape(str(hr['Lyga']))}</td>"
            f"<td style='padding:5px'>{html.escape(str(hr['Rungtynes']))}</td>"
            f"<td style='padding:5px'>{html.escape(str(hr['Spejimas_Kodas']))}</td>"
            f"<td style='padding:5px'>{html.escape(str(hr['Tikras_Rezultatas']))}</td>"
            f"<td style='padding:5px'>{bd}</td></tr>"
        )

    h_net = sum((float(b["w"]) - float(b["s"])) if b.get("st") in ("Laimeta", "Cashout") else (-float(b["s"]) if b.get("st") == "Pralaimeta" else 0.0) for b in ai_st.get("bets", []))
    h_stk = sum(float(b["s"]) for b in ai_st.get("bets", []) if b.get("st") in ("Laimeta", "Pralaimeta", "Cashout"))
    h_pct = (h_net / h_stk * 100.0) if h_stk > 0 else 0.0
    h_clr = "#4ade80" if h_net > 0 else ("#f87171" if h_net < 0 else "#94a3b8")
    # Kaupiamojo pelno SVG grafikas + balta issokanti lentele ant kiekvieno tasko
    settled_chrono = [b for b in reversed(ai_st.get("bets", [])) if b.get("st") in ("Laimeta", "Pralaimeta", "Grazinta", "Cashout")]
    pts_data = [{"dt": "Pradzia", "match": "Pradinis balansas", "pick": "Startas (1000.00 EUR)", "delta": 0.0, "bal": 0.0, "day": ""}]
    daily_pnl = {today_str: 0.0}
    cur_v = 0.0
    for b in settled_chrono:
        d_day = str(b.get("d", ""))[:10] or "Kita"
        delta = 0.0
        if b.get("st") in ("Laimeta", "Cashout"):
            delta = float(b["w"]) - float(b["s"])
        elif b.get("st") == "Pralaimeta":
            delta = -float(b["s"])
        cur_v = round(cur_v + delta, 2)
        daily_pnl[d_day] = round(daily_pnl.get(d_day, 0.0) + delta, 2)
        pts_data.append({
            "dt": str(b.get("d", "")),
            "match": str(b.get("m", "")).split("|")[-1].strip(),
            "pick": f"{b.get('p', '')} (@{b.get('o', '')})",
            "delta": round(delta, 2),
            "bal": cur_v,
            "day": d_day,
        })

    daily_badges = (
        "<button type='button' class='day-btn' data-day='ALL' onclick=\"filterHistDay('ALL',this)\" "
        "style='padding:2px 8px;font-size:11px;background:#1e3a8a;color:#fff;border:1px solid #60a5fa;border-radius:5px;cursor:pointer'>Visos dienos</button> "
        + " ".join(
            f"<button type='button' class='day-btn' data-day='{d}' onclick=\"filterHistDay('{d}',this)\" "
            f"style='padding:2px 8px;font-size:11px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:5px;cursor:pointer'>"
            f"{d[5:]}: <b style='color:{('#4ade80' if v > 0 else ('#f87171' if v < 0 else '#94a3b8'))}'>{v:+.2f} &#8364;</b></button>"
            for d, v in sorted(daily_pnl.items())
        )
    )

    svg_chart = ""
    if len(pts_data) >= 2:
        W, H, PAD = 780, 145, 22
        vals = [p["bal"] for p in pts_data]
        mn_v, mx_v = min(vals + [0.0]), max(vals + [0.0])
        span = max(10.0, mx_v - mn_v)
        coords = []
        for idx_p, item in enumerate(pts_data):
            px = PAD + (idx_p / (len(pts_data) - 1)) * (W - 2 * PAD)
            py = PAD + ((mx_v - item["bal"]) / span) * (H - 2 * PAD)
            coords.append((round(px, 1), round(py, 1), item))
        y0 = round(PAD + ((mx_v - 0.0) / span) * (H - 2 * PAD), 1)
        poly_pts = " ".join(f"{x},{y}" for x, y, _ in coords)
        area_pts = f"{coords[0][0]},{y0} " + poly_pts + f" {coords[-1][0]},{y0}"
        line_clr = "#4ade80" if vals[-1] >= 0 else "#f87171"
        fill_clr = "rgba(74,222,128,0.14)" if vals[-1] >= 0 else "rgba(248,113,113,0.14)"
        dots = ""
        for i, (x, y, it) in enumerate(coords):
            d_val = daily_pnl.get(it["day"], 0.0)
            p_clr = "#4ade80" if it["delta"] >= 0 else "#f87171"
            dots += (
                f"<circle cx='{x}' cy='{y}' r='4.5' fill='{p_clr}' stroke='#ffffff' stroke-width='1.5' style='cursor:pointer' "
                f"data-dt='{html.escape(it['dt'], quote=True)}' data-match='{html.escape(it['match'], quote=True)}' "
                f"data-pick='{html.escape(it['pick'], quote=True)}' data-delta='{it['delta']}' "
                f"data-dayv='{d_val}' data-bal='{it['bal']}' "
                f"onmouseenter='showTip(event,this)' onmousemove='moveTip(event)' onmouseleave='hideTip()' onclick='showTip(event,this)'/>"
            )
            if i == len(coords) - 1 or (i > 0 and i % max(1, len(coords) // 6) == 0):
                t_clr = "#4ade80" if it["bal"] >= 0 else "#f87171"
                dots += f"<text x='{x}' y='{max(11, y - 8)}' fill='{t_clr}' font-size='9.5' font-weight='700' text-anchor='middle' style='pointer-events:none'>{it['bal']:+.1f}&#8364;</text>"
        svg_chart = (
            f"<div style='background:#080c14;border:1px solid #1e293b;border-radius:8px;padding:8px 10px;margin-bottom:8px'>"
            f"<div style='display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:6px;font-size:12.5px;color:#cbd5e1;margin-bottom:6px'>"
            f"<span>&#128202; <b>Dienos rezultatai:</b> {daily_badges}</span>"
            f"<span style='color:#94a3b8'>Min: <b style='color:#f87171'>{min(vals):+.2f} &#8364;</b> | Max: <b style='color:#4ade80'>{max(vals):+.2f} &#8364;</b></span></div>"
            f"<svg viewBox='0 0 {W} {H}' style='width:100%;height:135px;display:block'>"
            f"<line x1='{PAD}' y1='{y0}' x2='{W-PAD}' y2='{y0}' stroke='#334155' stroke-dasharray='4,4' stroke-width='1'/>"
            f"<polygon points='{area_pts}' fill='{fill_clr}'/>"
            f"<polyline fill='none' stroke='{line_clr}' stroke-width='2.4' stroke-linejoin='round' points='{poly_pts}'/>"
            f"{dots}</svg></div>"
        )

    # Strategiju pelningumo suvestine
    strat_stats = {}
    for b in settled_chrono:
        pk_s = str(b.get("p", ""))
        if "EKSPRESAS" in pk_s: s_name = "\U0001f517 Ekspresas"
        elif "SNIPER" in pk_s: s_name = "\u26a1 Live Sniper"
        elif "COMEBACK" in pk_s: s_name = "\U0001f504 Comeback"
        elif "DNB" in pk_s: s_name = "\U0001f6e1\ufe0f DNB Smart"
        elif "RIZIKA" in pk_s: s_name = "\U0001f525 AI Rizika"
        elif "LIVE" in pk_s: s_name = "\U0001f534 AI Live"
        else: s_name = "\U0001f916 AI Value"
        rec = strat_stats.setdefault(s_name, [0, 0, 0.0])
        if b.get("st") == "Laimeta":
            rec[0] += 1
            rec[2] += (float(b["w"]) - float(b["s"]))
        elif b.get("st") == "Pralaimeta":
            rec[1] += 1
            rec[2] -= float(b["s"])

    strat_html = ""
    if strat_stats:
        cards = "".join(
            f"<span style='background:#0f172a;border:1px solid #1e293b;border-radius:6px;padding:3px 8px;font-size:11px'>"
            f"{k}: <b style='color:#38bdf8'>{v[0]}W/{v[1]}L</b> "
            f"(<b style='color:{('#4ade80' if v[2] >= 0 else '#f87171')}'>{v[2]:+.2f}&#8364;</b>)</span>"
            for k, v in sorted(strat_stats.items(), key=lambda x: x[1][2], reverse=True)
        )
        strat_html = f"<div style='display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px'>{cards}</div>"

    lg_pnl = {}
    for hr in hist_list:
        if hr["Statusas"] in ("Laimeta", "Pralaimeta", "Cashout"):
            lg_n = str(hr.get("Lyga", "Kita"))
            m_s = re.search(r"\|\s*([0-9.]+)\s*EUR", str(hr.get("Spejimas_Kodas", "")))
            sv_v = float(m_s.group(1)) if m_s else 0.0
            m_d = re.search(r"([+-][0-9.]+)\s*\u20ac", str(hr.get("Tikras_Rezultatas", "")))
            if hr["Statusas"] == "Laimeta" and m_d:
                lg_pnl[lg_n] = round(lg_pnl.get(lg_n, 0.0) + (float(m_d.group(1)) - sv_v), 2)
            elif hr["Statusas"] == "Cashout" and m_d:
                lg_pnl[lg_n] = round(lg_pnl.get(lg_n, 0.0) + float(m_d.group(1)), 2)
            elif hr["Statusas"] == "Pralaimeta":
                lg_pnl[lg_n] = round(lg_pnl.get(lg_n, 0.0) - sv_v, 2)
    top_lgs_html = ""
    if lg_pnl:
        top5_l = sorted(lg_pnl.items(), key=lambda x: x[1], reverse=True)[:5]
        badges_l = " ".join(
            f"<span style='background:#0f172a;border:1px solid #1e293b;border-radius:5px;padding:2px 7px;font-size:11px'>"
            f"{html.escape(k[:22])}: <b style='color:{('#4ade80' if v>=0 else '#f87171')}'>{v:+.2f}&#8364;</b></span>"
            for k, v in top5_l
        )
        top_lgs_html = f"<div style='margin-bottom:6px;font-size:11.5px;color:#94a3b8'>&#127942; <b>Pelningiausios lygos:</b> {badges_l}</div>"

    h_sum = (
        svg_chart + top_lgs_html + f"<div id='histSum' style='padding:6px 10px;margin-bottom:6px;background:#090d14;border:1px solid #1e293b;border-radius:6px;font-weight:700;font-size:12.5px'>"
        f"&#128200; Bendra Istorija: <span style='color:#38bdf8'>{wc}W / {lc}L</span> &nbsp;|&nbsp; "
        f"Balansas: <span style='color:{h_clr}'>{h_net:+.2f} &#8364; ({h_pct:+.1f}%)</span></div>"
    )

    ai_json_safe = json.dumps(ai_st, ensure_ascii=False).replace("</", "<\\/")
    now_hms = datetime.now(LT_TZ).strftime("%H:%M:%S")

    # 🏆 AI DIENOS TOP-3 geriausiu pasiulymu kortele
    _t3_pool = df[(df["Rezultatas"] == "Dar neįvyko") & (df["_has_odds"] == True)].copy()
    if _t3_pool.empty:
        _t3_pool = df[(df["Rezultatas"] == "Dar neįvyko")].copy()
    _t3_pool["_ev"] = pd.to_numeric(_t3_pool["Tikimybe_%"], errors="coerce").fillna(0) * pd.to_numeric(_t3_pool["Koeficientas"], errors="coerce").fillna(1.0)
    top3_df = _t3_pool.sort_values(by="_ev", ascending=False).head(3)
    top3_html = ""
    if not top3_df.empty:
        t3_cards = []
        for _, tr_r in top3_df.iterrows():
            t3_m = html.escape(strip_tags(tr_r["Rungtynes"]))
            t3_p = html.escape(str(tr_r["Statymas"]))
            t3_k = html.escape(str(tr_r["Koeficientas"]))
            t3_pr = html.escape(str(tr_r["Tikimybe_%"]))
            t3_dt = html.escape(str(tr_r["Data (LT)"]))
            t3_cards.append(
                f"<div class='top3-item' data-dt='{t3_dt}' data-m='{t3_m}' data-p='{t3_p}' data-o='{t3_k}' style='flex:1;min-width:250px;background:linear-gradient(135deg,#0f172a,#172033);border:1px solid #eab30866;border-radius:9px;padding:9px 12px'>"
                f"<div style='font-size:10.5px;color:#facc15;font-weight:700'>&#127942; TOP PICK &bull; {t3_dt}</div>"
                f"<div style='font-weight:800;color:#f8fafc;font-size:12.5px;margin:2px 0'>{t3_m}</div>"
                f"<div style='display:flex;justify-content:space-between;align-items:center;font-size:12px'>"
                f"<span style='color:#4ade80;font-weight:700'>{t3_p}</span>"
                f"<span style='background:#1e3a8a;color:#93c5fd;padding:2px 7px;border-radius:5px;font-weight:700'>@{t3_k} ({t3_pr}%)</span></div></div>"
            )
        top3_html = f"<div id='top3Box' style='display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;align-items:stretch'>{''.join(t3_cards)}<button onclick='placeTop3Combo()' style='background:linear-gradient(135deg,#b45309,#d97706);color:#fff;border:none;border-radius:9px;padding:10px 14px;font-weight:800'>&#9889; Sukurti Dienos Kupon&#261; ({len(t3_cards)}x)</button></div>"

    _t_bets = [b for b in ai_st.get("bets", []) if str(b.get("d", "")).startswith(today_str)]
    t_net_ui = sum((float(b["w"]) - float(b["s"])) if b.get("st") in ("Laimeta", "Cashout") else (-float(b["s"]) if b.get("st") == "Pralaimeta" else 0.0) for b in _t_bets)
    _tw = sum(1 for b in _t_bets if b.get("st") == "Laimeta")
    _tl = sum(1 for b in _t_bets if b.get("st") == "Pralaimeta")
    _tco = sum(1 for b in _t_bets if b.get("st") == "Cashout")
    t_clr_ui = "#4ade80" if t_net_ui > 0 else ("#f87171" if t_net_ui < 0 else "#94a3b8")
    live_cnt_ui = int((df["Rezultatas"].str.contains("LIVE", na=False)).sum())
    guard_txt_ui = f"{_tw}W/{_tl}L/{_tco}CO • " + ("🛑 Take-Profit" if t_net_ui >= 120.0 else ("🛑 Stop-Loss" if t_net_ui <= -80.0 else "🟢 Aktyvus"))
    max_win_ui = max([0.0] + [float(b["w"]) for b in ai_st.get("bets", []) if b.get("st") == "Laimeta"])

    cut_12h = time.time() - 43200
    b_12h = [b for b in ai_st.get("bets", []) if float(b.get("settled_ts", 0) or 0) >= cut_12h and b.get("st") in ("Laimeta", "Pralaimeta", "Cashout")]
    night_bar = ""
    if b_12h:
        nw = sum(1 for b in b_12h if b.get("st") == "Laimeta")
        nl = sum(1 for b in b_12h if b.get("st") == "Pralaimeta")
        nco = sum(1 for b in b_12h if b.get("st") == "Cashout")
        nnet = sum((float(b["w"]) - float(b["s"])) if b.get("st") in ("Laimeta", "Cashout") else -float(b["s"]) for b in b_12h)
        nclr = "#4ade80" if nnet >= 0 else "#f87171"
        night_bar = f"<div style='background:#0f172a;border:1px solid #334155;border-radius:8px;padding:6px 12px;margin-bottom:8px;font-size:12px;color:#cbd5e1'>&#127749; <b>Paskutini&#371; 12 val. ataskaita:</b> <b style='color:#38bdf8'>{nw}W / {nl}L / {nco}CO</b> &nbsp;|&nbsp; Rezultatas: <b style='color:{nclr}'>{nnet:+.2f} &#8364;</b></div>"
    top3_html = top3_html + night_bar + build_ai_brain_box()
    html_out = (
        HTML_TEMPLATE.replace("__COUNT__", str(len(df))).replace("__USER_PORT_BOX__", build_user_port_html(up_st)).replace("__TOP3_BOX__", "")
        .replace("__OPT_SALYS__", opt_s)
        .replace("__OPT_LYGOS__", opt_l)
        .replace("__HIST_CNT__", f"{wc}W/{lc}L")
        .replace("__HIST_SUM__", h_sum)
        .replace("__HIST_ROWS__", h_rows)
        .replace("__AI_STATUS__", html.escape(ai_txt))
        .replace("__UPDATED__", now_hms)
        .replace("__INIT_BANK__", f"{float(ai_st['bankroll']):.2f}")
        .replace("__INIT_INPLAY__", f"{sum(float(b['s']) for b in ai_st.get('bets', []) if b.get('st') == 'Laukiama'):.2f}")
        .replace("__INIT_CASHOUT__", f"{sum(float(b['w']) for b in ai_st.get('bets', []) if b.get('st') == 'Cashout'):.2f}")
        .replace("__INIT_TODAY__", f"{t_net_ui:+.2f}").replace("__INIT_ROI__", f"{h_pct:+.1f}").replace("__ROI_CLR__", h_clr)
        .replace("__TODAY_CLR__", t_clr_ui)
        .replace("__LIVE_CNT__", str(live_cnt_ui)).replace("__GUARD_TXT__", guard_txt_ui).replace("__MAX_WIN__", f"{max_win_ui:.2f}")
        .replace("__STREAK_BADGE__", streak_badge_ui)
        .replace("__MAIN_TABLE__", main_table_html)
        .replace("__AI_JSON__", ai_json_safe)
    )

    with open(SITE_HTML, "w", encoding="utf-8") as f:
        f.write(html_out)

    if not IS_CLOUD:
        with open(LOCAL_HTML, "w", encoding="utf-8") as f:
            f.write(html_out)
        try:
            if os.path.exists(BANKROLL_FILE):
                shutil.copyfile(BANKROLL_FILE, os.path.join(SITE_DIR, "bot_bankroll.json"))
            if os.path.exists(HISTORY_FILE):
                shutil.copyfile(HISTORY_FILE, os.path.join(SITE_DIR, "ai_atmintis.csv"))
            shutil.copyfile(__file__, os.path.join(SITE_DIR, "bot_cloud.py"))
        except Exception:
            pass
        now_ts = time.time()
        if os.path.exists(os.path.join(SITE_DIR, ".git")) and (now_ts - LAST_GIT_PUSH >= 120):
            try:
                lk = os.path.join(SITE_DIR, ".git", "index.lock")
                if os.path.exists(lk):
                    os.remove(lk)
                subprocess.run(["git", "add", "-A"], cwd=SITE_DIR, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                st_res = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=SITE_DIR)
                if st_res.returncode != 0:
                    subprocess.run(["git", "commit", "-m", "live stats update", "--quiet"], cwd=SITE_DIR, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    subprocess.run(["git", "push", "-f", "origin", "main", "--quiet"], cwd=SITE_DIR, check=True, timeout=45)
                    LAST_GIT_PUSH = now_ts
                    print(" -> GitHub svetaine atnaujinta!")
            except Exception as ge:
                print(" -> Git push praleistas:", ge)
        if not opened:
            # # # # # os.startfile(LOCAL_HTML)
            opened = True

    print(f"[{now_hms}] Atnaujinta! Bankroll: {ai_st['bankroll']} EUR | Macu: {len(df)}")
    return opened


if __name__ == "__main__":
    os.makedirs("/root/bettingbot/safe_vault", exist_ok=True)
    opened_flag = False
    err_streak = 0
    while True:
        try:
            opened_flag = run_cycle(opened_flag)
            err_streak = 0
            shutil.copyfile(__file__, "/root/bettingbot/safe_vault/bot_ok.py")
            if os.path.exists(BANKROLL_FILE):
                shutil.copyfile(BANKROLL_FILE, "/root/bettingbot/safe_vault/bankroll_ok.json")
        except Exception as e:
            err_streak += 1
            print("Klaida:", e)
            log_err(f"Cycle error ({err_streak}): {e}")
            if err_streak >= 2 and os.path.exists("/root/bettingbot/safe_vault/bot_ok.py"):
                shutil.copyfile("/root/bettingbot/safe_vault/bot_ok.py", __file__)
                os._exit(1)
        if IS_CLOUD:
            break
        time.sleep(120)