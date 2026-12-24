#!/usr/bin/env python3
"""Offline tests for check_domain.py — no network. Run: python3 test_check_domain.py"""
import check_domain as cd

passed = failed = 0

def check(label, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"ok   {label}")
    else:
        failed += 1
        print(f"FAIL {label}")

# normalize / validate
check("normalize url", cd.normalize_name("https://www.TokoNusantara.co.id/path?x=1") == "tokonusantara")
check("normalize spaces", cd.normalize_name("warung kopi nusantara") == "warung-kopi-nusantara")
check("normalize strips ext", cd.normalize_name("studiojakarta.ai.id") == "studiojakarta")
check("valid label", cd.is_valid_label("toko-nusantara2"))
check("invalid leading hyphen", not cd.is_valid_label("-toko"))
check("invalid underscore after normalize handled", cd.normalize_name("toko_nusantara") == "toko-nusantara")
check("invalid empty", not cd.is_valid_label(""))

# expand
domains, invalid = cd.expand_tokens(["tokonusantara", "warungkopi.id", "!!!", "tokonusantara"],
                                    ["id", "co.id"])
check("expand bare x exts + exact + dedupe",
      domains == ["tokonusantara.id", "tokonusantara.co.id", "warungkopi.id"])
check("expand invalid reported", invalid == ["!!!"])

# generator
names = cd.generate_names("kopi", "shop", 24)
check("generator count", len(names) == 24)
check("generator includes base", names[0] == "kopi")
check("generator indonesian affixes", any(n.startswith("toko") or n.startswith("warung") for n in names))
check("generator all valid", all(cd.is_valid_label(n) for n in names))

# RDAP parsing (shape captured from live rdap.pandi.id response for example.id)
sample = {
    "ldhName": "EXAMPLE.ID", "premiumDomain": True,
    "nameservers": [{"ldhName": "mitch.ns.cloudflare.com"}, {"ldhName": "nicole.ns.cloudflare.com"}],
    "entities": [{"roles": ["registrar"],
                  "vcardArray": ["vcard", [["version", {}, "text", "4.0"],
                                            ["fn", {}, "text", "PT Jagoan Hosting Indonesia"]]]}],
    "events": [{"eventAction": "registration", "eventDate": "2026-05-07T14:26:24Z"},
               {"eventAction": "expiration", "eventDate": "2027-05-07T23:59:59Z"}],
    "status": ["active"],
}
r = cd.parse_rdap("example.id", sample)
check("rdap taken", r.status == "taken")
check("rdap registrar", r.registrar == "PT Jagoan Hosting Indonesia")
check("rdap expiry", r.expires.startswith("2027-05-07"))
check("rdap premium", r.premium is True)
check("rdap nameservers", r.nameservers == ["mitch.ns.cloudflare.com", "nicole.ns.cloudflare.com"])

# scan helpers
check("scan normalize url", cd.normalize_scan_domain("https://www.DPR.go.id/path") == "www.dpr.go.id")
check("scan normalize bare adds .id", cd.normalize_scan_domain("tokonusantara") == "tokonusantara.id")
check("scan normalize invalid", cd.normalize_scan_domain("!!!") == "")
check("cdn detect akamai", cd.detect_cdn("www.dpr.go.id.edgesuite.net"))
check("cdn detect cloudflare org", cd.detect_cdn("Cloudflare, Inc."))
check("cdn no false positive", not cd.detect_cdn("PT Telekomunikasi Indonesia"))
check("reverse ipv4", cd.reverse_name("23.46.28.135") == "135.28.46.23.in-addr.arpa")
check("reverse ipv6", cd.reverse_name("2001:db8::1").endswith(".ip6.arpa")
      and cd.reverse_name("2001:db8::1").startswith("1.0.0.0."))

print(f"\n{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)
