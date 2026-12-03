"""Verify every manuscript reference against its DOI registry before it is cited.

    python research/scripts/verify_references.py

Crossref (api.crossref.org) for Crossref DOIs; doi.org content negotiation for DataCite DOIs
(arXiv). Only the DOI is sent, with a generic client name. Output:
research/paper/references_verified.json (registered title, authors, venue, year per DOI) and a
non-zero exit if any DOI fails to resolve.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UA = "VirusWatch-reference-check/1.0 (research reproducibility script)"

# key -> DOI. The key is how the manuscript cites the work.
DOIS = {
    "farrington1996": "10.2307/2983331",
    "noufaily2013": "10.1002/sim.5595",
    "stroup1989": "10.1002/sim.4780080312",
    "serfling1963": "10.2307/4591848",
    "hohle2007": "10.1007/s00180-007-0074-8",
    "salmon2016": "10.18637/jss.v070.i10",
    "unkel2012": "10.1111/j.1467-985X.2011.00714.x",
    "buckeridge2007": "10.1016/j.jbi.2006.09.003",
    # Corrected 2026-11-13: an earlier DOI resolved to a different article; this one was found
    # by title search and is verified below.
    "hutwagner2003": "10.1007/pl00022319",
    "bedubourg2017": "10.1371/journal.pone.0181227",
    "kleinman2006": "10.1177/0962280206071641",
    "rubin1976": "10.1093/biomet/63.3.581",
    "littlerubin2019": "10.1002/9781119482260",
    "gibbons2014": "10.1186/1471-2458-14-147",
    "hohle2014": "10.1111/biom.12194",
    "mcgough2020": "10.1371/journal.pcbi.1007735",
    "sen1968": "10.1080/01621459.1968.10480934",
    "mann1945": "10.2307/1907187",
    "flahault1998": "10.1001/jama.280.15.1330",
    "wilkinson2016": "10.1038/sdata.2016.18",
    "ji2023": "10.1145/3571730",
    "lewis2020": "10.48550/arXiv.2005.11401",
    "es2023": "10.48550/arXiv.2309.15217",
    "bashir2019": "10.1093/eurpub/ckz186.499",
    "haq2024": "10.26719/emhj.24.026",
    "abdullah2019": "10.21307/pjm-2019-013",
}


def fetch_json(url: str, accept: str = "application/json") -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def resolve(doi: str) -> dict:
    if doi.startswith("10.48550/"):
        m = fetch_json(f"https://doi.org/{doi}", "application/vnd.citationstyles.csl+json")
        registry = "DataCite (via doi.org)"
    else:
        m = fetch_json(f"https://api.crossref.org/works/{doi}")["message"]
        registry = "Crossref"
    title = m.get("title")
    title = title[0] if isinstance(title, list) else title
    container = m.get("container-title")
    container = container[0] if isinstance(container, list) and container else container
    issued = (m.get("issued") or m.get("published-print") or m.get("published-online") or {})
    year = (issued.get("date-parts") or [[None]])[0][0]
    authors = [
        f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")
        for a in (m.get("author") or [])
    ]
    return {
        "doi": doi, "registry": registry, "title": title, "container": container,
        "publisher": m.get("publisher"), "year": year, "volume": m.get("volume"),
        "issue": m.get("issue"), "page": m.get("page"), "authors": authors,
        "url": f"https://doi.org/{doi}",
    }


def main() -> int:
    out, failed = {}, []
    for key, doi in DOIS.items():
        try:
            out[key] = resolve(doi)
            print(f"OK   {key:16} {out[key]['year']}  {(out[key]['title'] or '')[:80]}")
        except (urllib.error.URLError, KeyError, ValueError) as exc:
            failed.append(key)
            print(f"FAIL {key:16} {doi}  ({type(exc).__name__}: {exc})")
        time.sleep(1.5)  # be polite to the registries (Crossref rate-limits bursts)
    path = ROOT / "research" / "paper" / "references_verified.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"verified": out, "failed": failed}, indent=2, ensure_ascii=False),
                    encoding="utf-8")
    print(f"\n{len(out)} verified, {len(failed)} failed -> {path.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
