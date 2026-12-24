#!/usr/bin/env python3
"""
CariDomain automation CLI — bulk-check Indonesian (.id) domain availability
against the official PANDI RDAP service. Standard library only.

Examples:
  python3 check_domain.py tokonusantara warungkopi
  python3 check_domain.py --ext id,co.id,my.id,ai.id tokonusantara
  python3 check_domain.py --file names.txt --csv hasil.csv
  python3 check_domain.py --generate kopi --category shop --only-available
  python3 check_domain.py --file names.txt --json hasil.json --workers 4

Status meanings:
  available = no record in PANDI RDAP (final confirmation still at a registrar;
              premium/reserved/trademark/restricted names can still be rejected)
  taken     = registry record exists (registrar/expiry included when published)
  unknown   = could not be confirmed (network error, rate limit, bad response)

Exit code: 0 = run completed, 2 = usage/input error.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field

RDAP_BASE = "https://rdap.pandi.id/rdap/domain/"
ALL_EXTS = [
    "id", "co.id", "my.id", "web.id", "biz.id", "ai.id",
    "or.id", "ac.id", "sch.id", "ponpes.id", "net.id",
    "desa.id", "go.id", "mil.id",
]
POPULAR_EXTS = ["id", "co.id", "my.id", "web.id", "biz.id", "ai.id"]
KNOWN_EXTS = sorted(ALL_EXTS, key=len, reverse=True)
LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

GENERATOR = {
    "general": (["get", "go", "my", "hello", "halo"],
                ["hub", "lab", "go", "ku", "kita", "nusantara", "digital", "online", "studio", "works", "space"]),
    "shop": (["toko", "warung", "usaha", "gerai", "lapak", "kedai"],
             ["shop", "store", "mart", "ku", "kita", "online", "nusantara", "jaya", "makmur", "sejahtera", "berkah"]),
    "tech": (["get", "go", "use", "try"],
             ["tech", "labs", "hub", "ai", "cloud", "digital", "data", "soft", "dev", "systems", "logic"]),
    "food": (["warung", "kedai", "dapur", "rasa"],
             ["food", "kitchen", "dapur", "rasa", "nikmat", "lezat", "kita", "ku", "nusantara", "corner"]),
    "service": (["jasa", "layanan", "solusi", "mitra"],
                ["pro", "express", "cepat", "terpercaya", "solusi", "mitra", "group", "jaya", "utama"]),
    "personal": (["hello", "halo", "its", "iam"],
                 ["dev", "works", "studio", "space", "lab", "notes", "journey"]),
}


@dataclass
class Result:
    domain: str
    status: str  # available | taken | unknown
    source: str = "rdap"
    registrar: str = ""
    registered: str = ""
    expires: str = ""
    premium: bool = False
    nameservers: list = field(default_factory=list)
    status_codes: str = ""
    note: str = ""


def normalize_name(raw: str) -> str:
    s = raw.strip().lower()
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    s = re.split(r"[/?#]", s)[0]
    for ext in KNOWN_EXTS:
        if s.endswith("." + ext):
            s = s[: -(len(ext) + 1)]
            break
    s = re.sub(r"[\s_]+", "-", s)
    s = re.sub(r"[^a-z0-9-]", "", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s


def is_valid_label(name: str) -> bool:
    return bool(LABEL_RE.match(name)) and len(name) <= 63


def split_domain(domain: str) -> tuple[str, str]:
    for ext in KNOWN_EXTS:
        if domain.endswith("." + ext):
            return domain[: -(len(ext) + 1)], ext
    name, _, ext = domain.rpartition(".")
    return name, ext


def expand_tokens(tokens: list[str], exts: list[str]) -> tuple[list[str], list[str]]:
    domains: list[str] = []
    seen: set[str] = set()
    invalid: list[str] = []
    for tok in tokens:
        clean = re.split(r"[/?#]", re.sub(r"^www\.", "", re.sub(r"^https?://", "", tok.strip().lower())))[0]
        has_known_ext = any(clean.endswith("." + e) and len(clean) > len(e) + 1 for e in KNOWN_EXTS)
        if has_known_ext:
            name, _ = split_domain(clean)
            candidates = [clean] if is_valid_label(name) else []
        else:
            name = normalize_name(tok)
            candidates = [f"{name}.{e}" for e in exts] if is_valid_label(name) else []
        if not candidates:
            invalid.append(tok)
        for d in candidates:
            if d not in seen:
                seen.add(d)
                domains.append(d)
    return domains, invalid


def generate_names(keyword: str, category: str, count: int) -> list[str]:
    words = [w for w in normalize_name(keyword).split("-") if w]
    joined = "".join(words)
    prefixes, suffixes = GENERATOR.get(category, GENERATOR["general"])
    out: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        if is_valid_label(name) and len(name) >= 3 and name not in seen:
            seen.add(name)
            out.append(name)

    add(joined)
    if len(words) > 1:
        add("-".join(words))
    for suf in suffixes:
        add(joined + suf)
    for pre in prefixes:
        add(pre + joined)
    for suf in suffixes:
        add(f"{joined}-{suf}")
    for pre in prefixes:
        add(f"{pre}-{joined}")
    for pre in prefixes:
        for suf in suffixes:
            add(pre + joined + suf)
    return out[:count]


def parse_rdap(domain: str, data: dict) -> Result:
    events = {ev.get("eventAction"): ev.get("eventDate", "") for ev in data.get("events", [])}
    registrar = ""
    for ent in data.get("entities", []):
        if "registrar" in (ent.get("roles") or []):
            vcard = ent.get("vcardArray") or []
            if len(vcard) > 1 and isinstance(vcard[1], list):
                for fld in vcard[1]:
                    if len(fld) > 3 and fld[0] == "fn" and fld[3]:
                        registrar = str(fld[3])
    return Result(
        domain=domain,
        status="taken",
        registrar=registrar,
        registered=events.get("registration", ""),
        expires=events.get("expiration", ""),
        premium=bool(data.get("premiumDomain")),
        nameservers=[str(n.get("ldhName", "")).lower() for n in data.get("nameservers", []) if n.get("ldhName")],
        status_codes=", ".join(data.get("status") or []),
    )


def check_domain(domain: str, timeout: float = 10.0, retries: int = 1) -> Result:
    url = RDAP_BASE + domain
    req = urllib.request.Request(url, headers={
        "Accept": "application/rdap+json",
        "User-Agent": "CariDomain-CLI/1.0 (bulk .id availability check)",
    })
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
                return parse_rdap(domain, data)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return Result(domain=domain, status="available",
                              note="No RDAP record; confirm at registrar (premium/reserved may still block).")
            if e.code == 429 and attempt < retries:
                time.sleep(2.0 * (attempt + 1))
                continue
            return Result(domain=domain, status="unknown", note=f"RDAP HTTP {e.code}")
        except Exception as e:  # network, DNS, timeout, bad JSON
            if attempt < retries:
                time.sleep(1.0)
                continue
            return Result(domain=domain, status="unknown", note=f"{type(e).__name__}: {e}")
    return Result(domain=domain, status="unknown", note="unreachable")


CDN_HINTS = ["akamai", "edgesuite", "akamaihd", "cloudflare", "fastly", "cloudfront",
             "bunnycdn", "keycdn", "edgecast", "limelight", "cdn77", "stackpath"]
DNS_TYPES = ["A", "AAAA", "CNAME", "MX", "TXT", "NS", "SOA", "CAA", "DS"]
DNS_STATUS = {0: "NOERROR", 1: "FORMERR", 2: "SERVFAIL", 3: "NXDOMAIN", 4: "NOTIMP", 5: "REFUSED"}


def normalize_scan_domain(raw: str) -> str:
    s = re.sub(r"^https?://", "", raw.strip().lower())
    s = re.split(r"[/?#]", s)[0].rstrip(".")
    if s and "." not in s:
        s += ".id"
    labels = s.split(".")
    if len(labels) < 2 or not all(is_valid_label(x) for x in labels):
        return ""
    return s


def detect_cdn(text: str) -> bool:
    s = (text or "").lower()
    return any(h in s for h in CDN_HINTS)


def reverse_name(ip: str) -> str:
    if ":" in ip:
        head, _, tail = ip.partition("::")
        head_g = head.split(":") if head else []
        tail_g = tail.split(":") if tail else []
        while len(head_g) + len(tail_g) < 8:
            head_g.append("0")
        groups = [g.zfill(4) for g in head_g + tail_g]
        return ".".join(reversed("".join(groups))) + ".ip6.arpa"
    return ".".join(reversed(ip.split("."))) + ".in-addr.arpa"


def _get_json(url: str, headers: dict | None = None, timeout: float = 15.0):
    req = urllib.request.Request(url, headers=headers or {
        "Accept": "application/json",
        "User-Agent": "CariDomain-CLI/1.0 (public DNS scan)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def doh(name: str, rtype: str) -> dict:
    try:
        data = _get_json(f"https://dns.google/resolve?name={name}&type={rtype}", timeout=9)
        return {"status": data.get("Status"), "ad": bool(data.get("AD")),
                "answers": [{"name": str(a.get("name", "")).rstrip("."), "type": a.get("type"),
                             "ttl": a.get("TTL"), "data": str(a.get("data", ""))}
                            for a in data.get("Answer", [])]}
    except Exception:
        return {"status": -1, "ad": False, "answers": []}


def scan_domain(domain: str) -> dict:
    """Public-data scan: RDAP (.id), DNS records, public IPs + ASN, mail, CT subdomains."""
    name, ext = split_domain(domain)
    registrable = f"{name}.{ext}"
    report: dict = {"domain": domain, "rdap": None, "dns": {}, "ips": [],
                    "mail": {"mx": [], "spf": "", "dmarc": ""},
                    "subdomains": [], "subdomain_source": "", "alerts": []}
    if domain.endswith(".id"):
        r = check_domain(registrable, retries=0)
        report["rdap"] = asdict(r)
        if re.search(r"expired|parking", " ".join(r.nameservers), re.I) or \
           re.search(r"auto renew|redemption|pending delete", r.status_codes, re.I):
            report["alerts"].append("nameservers expired/parking or domain in auto-renew/redemption: DNS likely dead")
    for rtype in DNS_TYPES:
        report["dns"][rtype] = doh(domain, rtype)
    www = doh("www." + domain, "A") if not domain.startswith("www.") else {"answers": []}
    report["www"] = www
    a_status = report["dns"]["A"]["status"]
    report["dns_status"] = DNS_STATUS.get(a_status, str(a_status))
    if a_status == 2:
        report["alerts"].append("SERVFAIL: nameservers do not answer public resolvers")
    if a_status == 3:
        report["alerts"].append("NXDOMAIN: name does not exist in public DNS")
    report["mail"]["mx"] = [a["data"] for a in report["dns"]["MX"]["answers"]]
    txt = [a["data"].strip('"') for a in report["dns"]["TXT"]["answers"]]
    report["mail"]["spf"] = next((x for x in txt if x.lower().startswith("v=spf1")), "")
    dmarc = doh("_dmarc." + domain, "TXT")
    report["mail"]["dmarc"] = next(
        (a["data"].strip('"') for a in dmarc["answers"]
         if a["data"].strip('"').lower().startswith("v=dmarc1")), "")
    cname_text = " ".join(a["data"] for a in report["dns"]["CNAME"]["answers"] + www["answers"]
                          + report["dns"]["NS"]["answers"])
    cdn_by_dns = detect_cdn(cname_text)
    found: dict[str, str] = {}
    for answers, via in ((report["dns"]["A"]["answers"], domain),
                         (report["dns"]["AAAA"]["answers"], domain),
                         (www["answers"], "www." + domain)):
        for a in answers:
            if a["type"] in (1, 28):
                found.setdefault(a["data"], via)
    for ip, via in list(found.items())[:12]:
        entry = {"ip": ip, "via": via, "cdn_edge": cdn_by_dns, "info": None, "ptr": ""}
        try:
            d = _get_json(f"https://ipwho.is/{ip}", timeout=9)
            if d.get("success") is not False:
                conn = d.get("connection") or {}
                entry["info"] = {"country": d.get("country", ""), "city": d.get("city", ""),
                                 "isp": conn.get("isp") or conn.get("org", ""),
                                 "org": conn.get("org", ""),
                                 "asn": f"AS{conn['asn']}" if conn.get("asn") else ""}
                if detect_cdn(entry["info"]["org"] + " " + entry["info"]["isp"]):
                    entry["cdn_edge"] = True
        except Exception:
            pass
        ptr = doh(reverse_name(ip), "PTR")
        if ptr["answers"]:
            entry["ptr"] = ptr["answers"][0]["data"].rstrip(".")
        report["ips"].append(entry)
    base = registrable if domain.endswith(".id") else ".".join(domain.split(".")[-2:])
    names: set[str] = set()
    try:
        rows = _get_json("https://api.certspotter.com/v1/issuances?domain=" + base +
                         "&include_subdomains=true&expand=dns_names")
        for row in rows:
            for n in row.get("dns_names", []):
                names.add(str(n).lower().removeprefix("*."))
        if names:
            report["subdomain_source"] = "CertSpotter"
    except Exception:
        pass
    report["subdomains"] = sorted(n for n in names if n == base or n.endswith("." + base))
    return report


def print_scan(report: dict) -> None:
    print(f"=== SCAN {report['domain']} ===")
    for alert in report["alerts"]:
        print(f"WARNING: {alert}")
    rdap = report.get("rdap")
    if rdap:
        print(f"RDAP: {rdap['status']} registrar={rdap['registrar'] or '-'} "
              f"registered={rdap['registered'][:10] or '-'} expires={rdap['expires'][:10] or '-'} "
              f"ns={', '.join(rdap['nameservers']) or '-'} status={rdap['status_codes'] or '-'}")
    print(f"DNS status: {report['dns_status']}")
    for rtype in DNS_TYPES:
        for a in report["dns"][rtype]["answers"]:
            print(f"  {rtype:<6} {a['data']}  (TTL {a['ttl']})")
    for a in report.get("www", {}).get("answers", []):
        print(f"  www    {a['data']}  (TTL {a['ttl']})")
    print("Public IPs (CDN edge IPs are NOT origin IPs):")
    if not report["ips"]:
        print("  none resolve right now")
    for e in report["ips"]:
        info = e["info"] or {}
        print(f"  {e['ip']} via {e['via']}" + (" [CDN EDGE]" if e["cdn_edge"] else "") +
              f" {info.get('country','')} {info.get('city','')} {info.get('isp','')} {info.get('asn','')}".rstrip() +
              (f" PTR {e['ptr']}" if e["ptr"] else ""))
    mail = report["mail"]
    print(f"Mail: MX={', '.join(mail['mx']) or 'none'} SPF={mail['spf'] or 'none'} DMARC={mail['dmarc'] or 'none'}")
    print(f"Subdomains ({len(report['subdomains'])}, {report['subdomain_source'] or 'no source'}):")
    for n in report["subdomains"][:100]:
        print(f"  {n}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Bulk-check Indonesian .id domain availability via PANDI RDAP.")
    p.add_argument("names", nargs="*", help="Bare names or full .id domains")
    p.add_argument("--file", help="Text file with one name/domain per line (# comments allowed)")
    p.add_argument("--ext", default=",".join(POPULAR_EXTS),
                   help=f"Comma-separated extensions for bare names (default: {','.join(POPULAR_EXTS)}; 'all' = every .id extension)")
    p.add_argument("--generate", metavar="KEYWORD", help="Generate name variations from a keyword, then check them")
    p.add_argument("--category", default="general", choices=sorted(GENERATOR), help="Generator category")
    p.add_argument("--count", type=int, default=24, help="Generated variations to check (default 24)")
    p.add_argument("--workers", type=int, default=4, help="Parallel checks (default 4, keep it polite)")
    p.add_argument("--only-available", action="store_true", help="Only print available domains")
    p.add_argument("--csv", metavar="PATH", help="Write results to CSV")
    p.add_argument("--json", metavar="PATH", help="Write results to JSON")
    p.add_argument("--scan", metavar="DOMAIN",
                   help="Scan one full domain: RDAP, DNS records, public IPs/ASN, mail, CT subdomains")
    args = p.parse_args(argv)

    if args.scan:
        domain = normalize_scan_domain(args.scan)
        if not domain:
            print(f"Invalid domain: {args.scan}", file=sys.stderr)
            return 2
        report = scan_domain(domain)
        print_scan(report)
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2, ensure_ascii=False)
            print(f"JSON written: {args.json}", file=sys.stderr)
        return 0

    if args.ext.strip().lower() == "all":
        exts = ALL_EXTS
    else:
        exts = [e.strip().lstrip(".") for e in args.ext.split(",") if e.strip()]
        bad = [e for e in exts if e not in ALL_EXTS]
        if bad:
            print(f"Unknown extension(s): {', '.join(bad)}. Valid: {', '.join(ALL_EXTS)}", file=sys.stderr)
            return 2

    tokens = list(args.names)
    if args.file:
        try:
            with open(args.file, encoding="utf-8") as fh:
                tokens += [ln.strip() for ln in fh if ln.strip() and not ln.strip().startswith("#")]
        except OSError as e:
            print(f"Cannot read --file: {e}", file=sys.stderr)
            return 2
    if args.generate:
        tokens += generate_names(args.generate, args.category, args.count)
    if not tokens:
        p.print_usage(sys.stderr)
        print("Give at least one name, --file, or --generate KEYWORD.", file=sys.stderr)
        return 2

    domains, invalid = expand_tokens(tokens, exts)
    for tok in invalid:
        print(f"skipped invalid: {tok}", file=sys.stderr)
    if not domains:
        print("No valid domains to check.", file=sys.stderr)
        return 2

    print(f"Checking {len(domains)} domain(s) via PANDI RDAP ({args.workers} parallel)...", file=sys.stderr)
    results: dict[str, Result] = {}
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = {pool.submit(check_domain, d): d for d in domains}
        for fut in as_completed(futures):
            results[futures[fut]] = fut.result()
    ordered = [results[d] for d in domains]

    counts = {"available": 0, "taken": 0, "unknown": 0}
    for r in ordered:
        counts[r.status] = counts.get(r.status, 0) + 1
        if args.only_available and r.status != "available":
            continue
        extra = ""
        if r.status == "taken" and r.expires:
            extra = f"  expires {r.expires[:10]}" + (f"  registrar {r.registrar}" if r.registrar else "")
        elif r.note:
            extra = f"  {r.note}"
        print(f"{r.status.upper():<10} {r.domain}{extra}")
    print(f"\nDone: {counts['available']} available, {counts['taken']} taken, "
          f"{counts['unknown']} unknown, {len(ordered)} checked.", file=sys.stderr)

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["domain", "status", "source", "registrar", "registered", "expires",
                        "premium", "nameservers", "status_codes", "note"])
            for r in ordered:
                w.writerow([r.domain, r.status, r.source, r.registrar, r.registered, r.expires,
                            "yes" if r.premium else "no", " ".join(r.nameservers), r.status_codes, r.note])
        print(f"CSV written: {args.csv}", file=sys.stderr)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump([asdict(r) for r in ordered], fh, indent=2, ensure_ascii=False)
        print(f"JSON written: {args.json}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
