#!/usr/bin/env python3
"""Watcher: new tech alternance offers in Ile-de-France -> Telegram.

Sources (all public or official APIs):
  - LinkedIn public guest job pages
  - Free-Work public API
  - France Travail "Offres d'emploi v2" API (only if FT_CLIENT_ID / FT_CLIENT_SECRET are set)
Keeps only new offers whose title looks like a tech role, drops school ads, confirms the
contract is an alternance / apprenticeship, sends one Telegram message, saves ids to seen.json.
Env: TG_TOKEN, TG_CHAT, optional FT_CLIENT_ID, FT_CLIENT_SECRET.
"""
import html, json, os, re, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path

SEEN = Path(__file__).with_name("seen.json")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8"}

TERMS = ["devops", "cloud", "sre", "platform engineer", "kubernetes", "infrastructure",
         "devsecops", "data engineer", "mlops", "ingénieur IA", "machine learning"]
IDF_CITIES = re.compile(r"paris|[iî]le-de-france|hauts-de-seine|seine|val-de-marne|val-d'oise|essonne|"
                        r"yvelines|\b7[5578]\b|\b9[1-5]\b|la d[ée]fense|courbevoie|puteaux|nanterre|"
                        r"boulogne|issy|levallois|saint-denis|montreuil|v[ée]lizy|massy|clichy|"
                        r"neuilly|rueil|cr[ée]teil|ivry|vincennes|pantin|guyancourt|saclay|palaiseau", re.I)

WANT = re.compile(r"devops|devsecops|\bsre\b|site reliability|cloud|platform|plateforme|kubernetes|"
                  r"infra|syst[eè]me|linux|data engineer|ing[ée]nieur data|mlops|machine learning|"
                  r"\bia\b|\bai\b|intelligence artificielle|llm|backend|python|automatisation|"
                  r"s[ée]curit[ée]|cyber|r[ée]seau", re.I)
DROP_TITLE = re.compile(r"commercial|business developer|marketing|social media|community|recrut|"
                        r"comptab|power ?bi|reporting|juriste|vente|sales|\bbts\b|helpdesk|"
                        r"technicien support|chef de projet", re.I)
DROP_COMPANY = re.compile(r"iscod|redsup|eemi|studi|enaco|f2i|ifae|2i academy|aurlom|openclassrooms|"
                          r"hexagone|nexa|immersia|studency|galileo|ipssi|efrei|esgi|epsi|auticon|"
                          r"school|[ée]cole|\bcfa\b|academy|formation|walter learning", re.I)
INTERN = re.compile(r"\bstage\b|stagiaire|\bintern\b|internship", re.I)
SENIOR = re.compile(r"\b(senior|principal|staff|lead|head|director|directeur|manager|confirm[ée])\b", re.I)
PERMANENT = re.compile(r"\bCDI\b|permanent (?:position|contract|role)|full[- ]time permanent", re.I)
CONTRACT = re.compile(r"altern|apprenti|apprentissage|work[- ]?study|work and study|study[- ]work|"
                      r"contrat (?:de )?pro\b|contrat de professionnalisation|professionnalisation|"
                      r"\bCFA\b|rythme (?:d'|de l')?(?:alternance|[ée]cole)|(?:semaines?|jours?) (?:en|à l')? ?[ée]cole|"
                      r"[ée]cole partenaire|cursus en entreprise|dual (?:study|education)|ausbildung|"
                      r"apprenticeship|degree apprentice", re.I)


def get(url, headers=None, data=None):
    for wait in (0, 5, 15):
        time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})}, data=data)
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503):
                print(f"  HTTP {e.code} {url[:80]}")
                return ""
        except Exception as e:
            print(f"  error {e} {url[:80]}")
    return ""


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


# ------------------------------------------------------------------ LinkedIn
def linkedin():
    out = []
    # 1) "alternance <term>" in any job type  2) "<term>" with LinkedIn type Internship (= "Stage / Alternance"
    # in France), to catch offers that only mention alternance indirectly
    searches = [{"keywords": f"alternance {t}"} for t in TERMS] + [{"keywords": t, "f_JT": "I"} for t in TERMS]
    for extra in searches:
        for start in range(0, 1000, 10):  # read every page until LinkedIn runs out of results
            q = urllib.parse.urlencode({**extra, "location": "Paris, Île-de-France, France",
                                        "f_TPR": "r86400", "sortBy": "DD", "start": start})
            cards = get("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?" + q).split("<li>")[1:]
            for c in cards:
                m = re.search(r"jobPosting:(\d+)", c)
                if not m:
                    continue
                g = lambda p: clean((re.search(p, c, re.S) or [None, ""])[1])
                out.append({"key": "li:" + m.group(1), "src": "LinkedIn", "id": m.group(1),
                            "title": g(r'base-search-card__title">(.*?)</h3>'),
                            "company": g(r'base-search-card__subtitle">(.*?)</h4>'),
                            "location": g(r'job-search-card__location">(.*?)</span>'),
                            "url": f"https://www.linkedin.com/jobs/view/{m.group(1)}/", "confirmed": False})
            if len(cards) < 10:
                break
            time.sleep(0.5)
        time.sleep(0.5)
    return out


def linkedin_confirm(job):
    page = get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job['id']}")
    if not page or "No longer accepting applications" in page:
        return False
    if CONTRACT.search(job["title"]):
        return True
    # Keep it if LinkedIn labels it alternance (employment type "Stage / Alternance",
    # level "Stagiaire / Alternant", EN "Apprenticeship")...
    crit = " ".join(clean(v) for v in re.findall(r'job-criteria-text[^>]*>(.*?)</span>', page, re.S))
    if re.search(r"altern|apprenti", crit, re.I):
        return True
    # Or the description mentions it, even indirectly (rythme école/entreprise, CFA, contrat pro, work-study...)
    m = re.search(r'show-more-less-html__markup[^>]*>(.*?)</div>', page, re.S)
    return bool(CONTRACT.search(clean(m.group(1) if m else "")))


# ------------------------------------------------------------------ Free-Work
def freework():
    out = []
    for t in TERMS:
        q = urllib.parse.urlencode({"searchKeywords": t, "contracts": "apprenticeship", "itemsPerPage": 50, "page": 1})
        try:
            d = json.loads(get("https://www.free-work.com/api/job_postings?" + q,
                               headers={"Accept": "application/ld+json"}) or "{}")
        except ValueError:
            continue
        for m in d.get("hydra:member", []):
            pub = (m.get("publishedAt") or "")[:10]
            if pub and time.time() - time.mktime(time.strptime(pub, "%Y-%m-%d")) > 3 * 86400:
                continue
            loc = (m.get("location") or {}).get("label") or ""
            if not IDF_CITIES.search(loc):
                continue
            job = (m.get("job") or {}).get("slug", "")
            out.append({"key": "fw:" + str(m.get("id")), "src": "Free-Work", "id": str(m.get("id")),
                        "title": clean(m.get("title")), "company": (m.get("company") or {}).get("name") or "",
                        "location": loc, "confirmed": True,
                        "url": f"https://www.free-work.com/fr/tech-it/job-mission/{job}/{m.get('slug')}"})
        time.sleep(0.5)
    return out


# ------------------------------------------------------------------ France Travail (official API)
def france_travail():
    cid, sec = os.environ.get("FT_CLIENT_ID"), os.environ.get("FT_CLIENT_SECRET")
    if not cid or not sec:
        return []
    body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid,
                                   "client_secret": sec, "scope": "api_offresdemploiv2 o2dsoffre"}).encode()
    try:
        tok = json.loads(get("https://entreprise.francetravail.fr/connexion/oauth2/access_token?realm=%2Fpartenaire",
                             headers={"Content-Type": "application/x-www-form-urlencoded"}, data=body))["access_token"]
    except Exception as e:
        print(f"  France Travail auth failed: {e}")
        return []
    out = []
    for t in TERMS:
        for nature in ("E2", "FS"):  # E2 = contrat d'apprentissage, FS = contrat de professionnalisation
            q = urllib.parse.urlencode({"motsCles": t, "region": "11", "natureContrat": nature,
                                        "publieeDepuis": 1, "range": "0-149"})
            raw = get("https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search?" + q,
                      headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"})
            try:
                res = json.loads(raw).get("resultats", []) if raw else []
            except ValueError:
                res = []
            for o in res:
                out.append({"key": "ft:" + o["id"], "src": "France Travail", "id": o["id"],
                            "title": o.get("intitule", ""), "company": (o.get("entreprise") or {}).get("nom", ""),
                            "location": (o.get("lieuTravail") or {}).get("libelle", ""), "confirmed": True,
                            "url": f"https://candidat.francetravail.fr/offres/recherche/detail/{o['id']}"})
            time.sleep(0.3)
    return out


# ------------------------------------------------------------------ Telegram
def telegram(text, silent=False):
    tok, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_CHAT")
    if not tok or not chat:
        print("telegram not configured"); return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000],
                                   "disable_web_page_preview": "true",
                                   "disable_notification": "true" if silent else "false"}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, timeout=20) as r:
        print("telegram", r.status)


def main():
    seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    # older ids were stored without a source prefix (LinkedIn only)
    seen |= {"li:" + s for s in seen if s.isdigit()}
    jobs, counts = {}, []
    for name, fn in (("LinkedIn", linkedin), ("Free-Work", freework), ("France Travail", france_travail)):
        got = fn()
        print(f"{name}: {len(got)}")
        counts.append(f"{name} {len(got)}")
        for j in got:
            jobs.setdefault(j["key"], j)
    new, titles = [], set()
    for key, j in jobs.items():
        if key in seen:
            continue
        seen.add(key)
        if not WANT.search(j["title"]) or DROP_TITLE.search(j["title"]) or DROP_COMPANY.search(j["company"]):
            continue
        if INTERN.search(j["title"]) and not CONTRACT.search(j["title"]):
            continue
        if not j["confirmed"] and not linkedin_confirm(j):
            continue
        dedup = (j["title"].lower()[:40], j["company"].lower())  # same offer posted on several sites
        if dedup in titles:
            continue
        titles.add(dedup)
        new.append(j)
    SEEN.write_text(json.dumps(sorted(s for s in seen if ":" in s)))
    print(f"{len(new)} new")
    for j in new:
        print(f"  NEW [{j['src']}] {j['title']} | {j['company']} | {j['location']} | {j['url']}")
    if not new:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Europe/Paris")).strftime("%H:%M")
        telegram(f"✅ {now} check done: no new offer ({', '.join(counts)})", silent=True)
    else:
        telegram("🔔 New alternance offer(s):\n\n" + "\n\n".join(
            f"• {j['title']} · {j['company']} ({j['location']}) [{j['src']}]\n{j['url']}" for j in new[:12]))


if __name__ == "__main__":
    main()
