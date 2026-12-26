#!/usr/bin/env python3
"""
RoffaTV 1082: compacte gids per land.

Haalt openbare XMLTV-bronnen per land op, voegt ze samen, schoont de zendernamen op
("São.Paulo/SP..Premiere.3.br" -> "Premiere 3"), houdt alleen de komende dagen over met titel,
tijden, categorie en een korte omschrijving, en schrijft:
  epg/countries/<land>.xml.gz      - de compacte gids
  roffatv/epg-catalog.json         - catalogus die de app leest (welk land, waar, hoe herkennen)
Het zware werk gebeurt hier (GitHub Actions), niet op de tv.
"""
import gzip, io, json, re, sys, time, urllib.request, unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

RAW = "https://raw.githubusercontent.com/anildooo/anildo-epg/main/"

COUNTRIES = {
    "br": {
        "name": "Brasil",
        "sources": [
            "https://epgshare01.online/epgshare01/epg_ripper_BR1.xml.gz",
            "https://epgshare01.online/epgshare01/epg_ripper_BR2.xml.gz",
        ],
        "days": 3,
        # Hoe de app Braziliaanse zenders in een playlist herkent
        "match": {"prefixes": ["BR", "BRA", "BRASIL", "BRAZIL"], "groups": ["brasil", "brazil", "brasileir", "brazilie", "brazilië"], "tvgSuffix": ".br"},
    },
    "it": {
        "name": "Italia",
        "sources": ["https://epgshare01.online/epgshare01/epg_ripper_IT1.xml.gz"],
        "days": 3,
        "match": {"prefixes": ["IT", "ITA", "ITALIA", "ITALY"], "groups": ["italia", "italy", "italian", "italie", "italië"], "tvgSuffix": ".it"},
    },
    "de": {
        "name": "Deutschland",
        "sources": ["https://epgshare01.online/epgshare01/epg_ripper_DE1.xml.gz"],
        "days": 2,  # groot land: 2 dagen houdt het bestand klein
        "match": {"prefixes": ["DE", "GER", "DEU", "GERMANY", "DEUTSCHLAND"], "groups": ["deutsch", "germany", "german", "duitsland", "duitse"], "tvgSuffix": ".de"},
    },
    "bg": {
        "name": "България",
        # tv.dir.bg (via iptv-org/epg in de workflow) heeft BNT 1-4, NOVA, Diema, Bulgaria ON AIR …
        "sources": ["file:grab/bg-dir.xml", "https://epgshare01.online/epgshare01/epg_ripper_BG1.xml.gz"],
        "days": 3,
        "match": {"prefixes": ["BG", "BUL", "BULGARIA"], "groups": ["bulgaria", "bulgar", "българ", "bulgarije"], "tvgSuffix": ".bg"},
    },
    "es": {
        "name": "España",
        "sources": ["https://epgshare01.online/epgshare01/epg_ripper_ES1.xml.gz"],
        "days": 2,
        "match": {"prefixes": ["ES", "ESP", "SPAIN", "ESPANA", "ESPAÑA"], "groups": ["spain", "espana", "españa", "spanish", "spanje", "spaanse"], "tvgSuffix": ".es"},
    },
    "pt": {
        "name": "Portugal",
        "sources": ["https://epgshare01.online/epgshare01/epg_ripper_PT1.xml.gz"],
        "days": 3,
        "match": {"prefixes": ["PT", "POR", "PORTUGAL"], "groups": ["portugal", "portugues"], "tvgSuffix": ".pt"},
    },
    "uk": {
        "name": "United Kingdom",
        "sources": ["https://epgshare01.online/epgshare01/epg_ripper_UK1.xml.gz"],
        "days": 2,
        "match": {"prefixes": ["UK", "GB", "ENGLAND"], "groups": ["uk sky", "uk ", "united kingdom", "engeland", "britain", "british"], "tvgSuffix": ".uk"},
    },
    "tr": {
        "name": "Türkiye",
        "sources": ["https://epgshare01.online/epgshare01/epg_ripper_TR1.xml.gz", "https://epgshare01.online/epgshare01/epg_ripper_TR3.xml.gz"],
        "days": 3,
        "match": {"prefixes": ["TR", "TUR", "TURKEY", "TURKIYE"], "groups": ["turk", "türk", "turkije"], "tvgSuffix": ".tr"},
    },
}

DESC_MAX = 220


def fetch(url):
    # 1092: lokaal bestand (bijv. gegrabd met iptv-org/epg in de workflow)
    if url.startswith("file:"):
        data = open(url[5:], "rb").read()
        return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
    req = urllib.request.Request(url, headers={"User-Agent": "RoffaTV-EPG/1.0"})
    data = urllib.request.urlopen(req, timeout=120).read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data


_CYR = dict(zip("абвгдежзийклмнопрстуфхцчшщъьюяАБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЬЮЯ",
                ["a","b","v","g","d","e","zh","z","i","y","k","l","m","n","o","p","r","s","t","u","f","h","ts","ch","sh","sht","a","","yu","ya",
                 "A","B","V","G","D","E","Zh","Z","I","Y","K","L","M","N","O","P","R","S","T","U","F","H","Ts","Ch","Sh","Sht","A","","Yu","Ya"]))


def clean_name(cid, display):
    """Leesbare zendernaam: stad/staat-voorvoegsel en landachtervoegsel weg, punten -> spaties."""
    s = display or cid
    s = re.sub(r"\s*\([^)]{3,}\)", "", s)               # "(f.k.a Boomerang TV)", "(БНТ1)" weg
    s = "".join(_CYR.get(c, c) for c in s)                 # "БНТ1" -> "BNT1"
    s = re.sub(r"^[^/]{2,40}/[A-Z]{2}(\.\.|\s+)", "", s)   # "São.Paulo/SP.." of "Belo Horizonte/MG "
    s = re.sub(r"\.(br|[a-z]{2})$", "", s)            # ".br"
    s = s.replace(".", " ").replace("³", "").strip()
    s = re.sub(r"\s+(HD\s+)?\d{3,4}$", "", s)  # zendernummer achteraan ("Rai 1 HD 101" -> "Rai 1")
    s = re.sub(r"\s+(HD|FHD|UHD|4K|SD|H\.?265)(\s+\d)?$", lambda m: m.group(2) or "", s, flags=re.I)  # kwaliteit weg ("HBO HD 2" -> "HBO 2")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def key(name):
    n = unicodedata.normalize("NFD", name.lower())
    n = "".join(c for c in n if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]", "", n)


_PAREN = re.compile(r"\s*\((?:[a-z]{1,2}|\d{1,2}|alt|backup)\)")
_CPREFIX = re.compile(r"^[a-z]{2,3}\s*[:|]\s*")
_QUALITY = re.compile(r"\b(hd|fhd|uhd|4k|sd|hevc|h265|raw|fullhd|1080p?|720p?|2160p?)\b")


def app_norm(name):
    """Zelfde sleutel als EpgMatcher.norm in de app (1089: zendernamen per land in de catalogus)."""
    n = unicodedata.normalize("NFD", name.lower().replace("ı", "i"))
    n = "".join(c for c in n if unicodedata.category(c) != "Mn")
    n = _PAREN.sub("", n)
    n = _CPREFIX.sub("", n)
    n = _QUALITY.sub("", n)
    return re.sub(r"[^a-z0-9]", "", n)


def parse_time(s):
    try:
        return datetime.strptime(s.strip()[:20], "%Y%m%d%H%M%S %z")
    except Exception:
        try:
            return datetime.strptime(s.strip()[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        except Exception:
            return None


def build(code, cfg):
    now = datetime.now(timezone.utc)
    t_from, t_to = now - timedelta(hours=4), now + timedelta(days=cfg["days"])
    channels = {}      # oude id -> (nieuwe id, naam, logo)
    by_key = {}        # genormaliseerde naam -> nieuwe id (dubbele regio's samenvoegen)
    progs = {}         # nieuwe id -> {start: element}
    for url in cfg["sources"]:
        try:
            data = fetch(url)
        except Exception as e:
            print(f"  ! {url}: {e}", file=sys.stderr)
            continue
        root = ET.fromstring(data)
        for ch in root.iter("channel"):
            cid = ch.get("id") or ""
            dn = ch.findtext("display-name") or ""
            name = clean_name(cid, dn)
            k = key(name)
            if not k:
                continue
            preferred = "São.Paulo" in cid or "/" not in cid
            if k in by_key:
                nid = by_key[k]
                # São Paulo (of zonder stad) gaat voor op andere regio's
                if preferred and not channels.get(nid + "#pref"):
                    channels[nid + "#pref"] = True
                channels[cid] = (nid, name, None)
                continue
            nid = re.sub(r"[^A-Za-z0-9]", "", name) + "." + code
            logo = ch.find("icon").get("src") if ch.find("icon") is not None else None
            by_key[k] = nid
            channels[cid] = (nid, name, logo)
            if preferred:
                channels[nid + "#pref"] = True
        for p in root.iter("programme"):
            m = channels.get(p.get("channel") or "")
            if not m or isinstance(m, bool):
                continue
            st, sp = parse_time(p.get("start", "")), parse_time(p.get("stop", ""))
            if not st or not sp or sp < t_from or st > t_to:
                continue
            slot = progs.setdefault(m[0], {})
            k2 = p.get("start")
            if k2 in slot:
                continue
            slot[k2] = (p.get("start"), p.get("stop"), p.findtext("title") or "", p.findtext("sub-title") or "",
                        p.findtext("category") or "", (p.findtext("desc") or "").strip())
    # Schrijven
    out = ET.Element("tv", {"generator-info-name": "RoffaTV country EPG", "source-info-name": "epgshare01"})
    names = {}
    for cid, v in channels.items():
        if isinstance(v, bool) or v[0] in names:
            continue
        names[v[0]] = v
    n_prog = 0
    for nid, (_, name, logo) in sorted(names.items(), key=lambda x: x[1][1].lower()):
        if nid not in progs:
            continue
        c = ET.SubElement(out, "channel", {"id": nid})
        ET.SubElement(c, "display-name").text = name
        if logo:
            ET.SubElement(c, "icon", {"src": logo})
    for nid in sorted(progs):
        for start in sorted(progs[nid]):
            st, sp, title, sub, cat, desc = progs[nid][start]
            e = ET.SubElement(out, "programme", {"channel": nid, "start": st, "stop": sp})
            ET.SubElement(e, "title").text = title
            if sub:
                ET.SubElement(e, "sub-title").text = sub
            if cat:
                ET.SubElement(e, "category").text = cat
            if desc:
                ET.SubElement(e, "desc").text = desc if len(desc) <= DESC_MAX else desc[:DESC_MAX].rsplit(" ", 1)[0] + "…"
            n_prog += 1
    buf = io.BytesIO()
    ET.ElementTree(out).write(buf, encoding="utf-8", xml_declaration=True)
    raw = buf.getvalue()
    path = f"epg/countries/{code}.xml.gz"
    import os
    os.makedirs("epg/countries", exist_ok=True)
    with gzip.GzipFile(path, "wb", mtime=0) as g:
        g.write(raw)
    n_ch = sum(1 for nid in names if nid in progs)
    print(f"{code}: {n_ch} zenders, {n_prog} programma's, {len(raw)/1e6:.1f} MB -> {os.path.getsize(path)/1e3:.0f} kB gz")
    keys = sorted({app_norm(v[1]) for nid, v in names.items() if nid in progs} - {""})
    return {"keys": keys, "name": cfg["name"], "url": RAW + path, "channels": n_ch, "programmes": n_prog,
            "bytes": os.path.getsize(path), "updated": int(time.time()), "match": cfg["match"]}


def main():
    try:
        catalog = json.load(open("roffatv/epg-catalog.json"))
    except Exception:
        catalog = {"version": 1, "countries": {}}
    built = {}
    for code, cfg in COUNTRIES.items():
        info = build(code, cfg)
        if info["programmes"] >= 50:
            built[code] = info
        else:
            print(f"::warning::{code}: te weinig programma's, catalogus niet bijgewerkt")
    # 1089: zendernamen per land, zonder namen die in meerdere landen voorkomen (Eurosport, Discovery …)
    from collections import Counter
    cnt = Counter(k for info in built.values() for k in set(info["keys"]))
    for code, info in built.items():
        keys = info.pop("keys")
        info["names"] = [k for k in keys if cnt[k] == 1 and len(k) >= 3]
        catalog["countries"][code] = info
        print(f"  {code}: {len(info['names'])} unieke zendernamen")
    catalog["version"] = 1
    catalog["updated"] = int(time.time())
    json.dump(catalog, open("roffatv/epg-catalog.json", "w"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
