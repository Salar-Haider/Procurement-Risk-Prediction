"""Bounded local coverage audit of official ANAC compiled OCDS exports.
No training, no labels, no IDs exported. Compiled snapshots are NOT versioned history.
"""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sys
from urllib.request import Request,urlopen
from uuid import uuid4

REGISTRY="https://data.open-contracting.org/en/publication/117"
MAX_COMPRESSED=200*1024**2
MAX_DECODED=2*1024**3
MAX_LINE=16*1024**2
def date(value):
    if not isinstance(value,str): return None
    try: return datetime.fromisoformat(value.replace("Z","+00:00")).date()
    except (ValueError,OverflowError): return None

def objects(v):
    return [x for x in v if isinstance(x,dict)] if isinstance(v,list) else []

def source_url(year):
    if year not in (2024,2025): raise ValueError("Only verified registry 2024/2025 links accepted")
    return f"{REGISTRY}/download?name={year}.jsonl.gz"

def download(path,year):
    if path.is_file(): return
    url=source_url(year); tmp=path.with_suffix(".partial")
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with urlopen(Request(url,headers={"User-Agent":"PRP-research-coverage-audit/1.0"}),timeout=120) as response,tmp.open("wb") as out:
            size=0
            limit=response.headers.get("Content-Length")
            if limit and int(limit)>MAX_COMPRESSED: raise ValueError("Compressed download exceeds limit")
            while True:
                block=response.read(1024*1024)
                if not block: break
                if size==0 and block[:2]!=b"\x1f\x8b": raise ValueError("Expected Gzip; server returned another format")
                size+=len(block)
                if size>MAX_COMPRESSED: raise ValueError("Compressed download exceeds limit")
                out.write(block)
                if size%(16*1024**2)==0: print(f"  {size/1024**2:.0f} MiB downloaded",flush=True)
        if size<2: raise ValueError("Empty download")
        tmp.replace(path)
    finally:
        if tmp.exists(): tmp.unlink()

def audit(path,year):
    if path.stat().st_size>MAX_COMPRESSED: raise ValueError("Compressed input exceeds limit")
    counts=Counter(); years=Counter(); types=Counter(); statuses=Counter()
    dig=hashlib.sha256()
    with path.open("rb") as raw:
        for block in iter(lambda:raw.read(1024*1024),b""):dig.update(block)
    decoded=0
    with gzip.open(path,"rb") as f:
        while True:
            line=f.readline(MAX_LINE+1)
            if not line: break
            decoded+=len(line)
            if len(line)>MAX_LINE or decoded>MAX_DECODED: raise ValueError("Decompressed audit limit exceeded")
            if not line.strip(): continue
            entry=json.loads(line)
            if not isinstance(entry,dict): raise ValueError("Unexpected JSONL record")
            counts["records"]+=1
            # Registry uses one compiled release per line; do not treat its first/last date as original snapshot.
            rec=entry.get("compiledRelease",entry)
            if not isinstance(rec,dict): raise ValueError("Invalid compiled release")
            if objects(entry.get("releases")): counts["records_with_release_list"]+=1
            if entry.get("versionedRelease"): counts["records_with_versioned_release"]+=1
            if rec.get("ocid"): counts["records_with_ocid"]+=1
            awards=objects(rec.get("awards")); contracts=objects(rec.get("contracts"))
            if awards: counts["records_with_awards"]+=1
            if contracts: counts["records_with_contracts"]+=1
            lookup={}
            for award in awards:
                if isinstance(award.get("id"),str): lookup.setdefault(award["id"],[]).append(award)
            for c in contracts:
                counts["contracts"]+=1
                period=c.get("period") if isinstance(c.get("period"),dict) else {}
                start=date(period.get("startDate")); end=date(period.get("endDate"))
                if end: counts["contracts_with_period_end"]+=1
                if start and end and end>=start:counts["contracts_with_ordered_period"]+=1
                linked=lookup.get(c.get("awardID"),[]) if isinstance(c.get("awardID"),str) else []
                ad=date(linked[0].get("date")) if len(linked)==1 else None
                if ad:
                    counts["contracts_with_unique_dated_award"]+=1; years[str(ad.year)]+=1
                    if ad.year>=2024: counts["contracts_with_post_2023_award"]+=1
                impl=c.get("implementation") if isinstance(c.get("implementation"),dict) else {}
                milestones=objects(impl.get("milestones"))
                if milestones: counts["contracts_with_implementation_milestones"]+=1
                any_pair=False; after_award=False
                for m in milestones:
                    counts["implementation_milestones"]+=1
                    # Limit aggregation to standard enumerations, not free-text source fields.
                    typ=m.get("type"); stat=m.get("status")
                    types[typ if isinstance(typ,str) and typ in {"preProcurement","approval","engagement","assessment","delivery","reporting","financing","payment"} else "other_or_missing"]+=1
                    statuses[stat if isinstance(stat,str) and stat in {"scheduled","met","notMet","partiallyMet"} else "other_or_missing"]+=1
                    due=date(m.get("dueDate")); met=date(m.get("dateMet"))
                    if due: counts["milestones_with_due_date"]+=1
                    if met: counts["milestones_with_date_met"]+=1
                    if typ=="delivery" and due and met:
                        counts["delivery_milestones_with_due_and_met"]+=1
                        any_pair=True
                        if ad and ad.year>=2024 and due>=ad and met>=ad: after_award=True
                if any_pair: counts["contracts_with_delivery_due_met_pair"]+=1
                if after_award: counts["post_2023_award_contracts_with_chronological_delivery_pair"]+=1
    if not counts["records"]: raise ValueError("No records")
    keys=("records","records_with_release_list","records_with_versioned_release","records_with_ocid","records_with_awards","records_with_contracts","contracts","contracts_with_period_end","contracts_with_ordered_period","contracts_with_unique_dated_award","contracts_with_post_2023_award","contracts_with_implementation_milestones","implementation_milestones","milestones_with_due_date","milestones_with_date_met","delivery_milestones_with_due_and_met","contracts_with_delivery_due_met_pair","post_2023_award_contracts_with_chronological_delivery_pair")
    return {"status":"coverage audit only; not training or holdout approval","registry":REGISTRY,"source_url":source_url(year),"export_year":year,
            "sha256":dig.hexdigest(),"bytes":path.stat().st_size,"decoded_bytes":decoded,
            "counts":{k:counts[k] for k in keys},"dated_linked_award_years":dict(years),
            "implementation_milestone_types":dict(types),"implementation_milestone_statuses":dict(statuses),
            "limitations":["Compiled latest snapshots cannot establish original due dates or award-time features; registry notes lack of change history.",
                           "Delivery milestones can describe intermediate tasks, not necessarily full contract completion.",
                           "Award-year counts and date pairs show coverage, not distinct deduplicated labels or proven final outcomes.",
                           "CIG/contract linkage, overlap, source license, semantics and selection require separate verification before using this data."]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True); p.add_argument("--year",type=int,choices=[2024,2025],default=2024)
    p.add_argument("--offline",action="store_true"); a=p.parse_args()
    root=a.root.resolve()
    path=root/"data/raw/anac_ocds"/f"{a.year}.jsonl.gz"
    try:
        if not a.offline:
            print(f"Checking official ANAC compiled OCDS export {a.year}...",flush=True)
            download(path,a.year)
        report=audit(path,a.year)
        folder=root/"data/processed/fresh_source_audits"/uuid4().hex[:12]; folder.mkdir(parents=True)
        target=folder/"anac_coverage_report.json"
        report["created_at_utc"]=datetime.now(timezone.utc).isoformat()
        target.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    except Exception as exc:
        print(f"ANAC coverage audit stopped: {type(exc).__name__}: {exc}",file=sys.stderr)
        print("No model trained. Phase 4B refinement can run separately.",file=sys.stderr); return 1
    print(json.dumps(report["counts"],indent=2),flush=True)
    print(f"ANAC coverage report: {target}",flush=True)
    print("Share only the aggregate report; no original deadline or completion labels inferred.",flush=True)
    return 0

if __name__=="__main__": raise SystemExit(main())
