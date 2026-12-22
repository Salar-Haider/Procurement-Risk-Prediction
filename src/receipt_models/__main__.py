"""Phase 4D Windows-friendly first ERP receipt modeling experiment."""
import argparse
import hashlib
import json
import platform
import re
import sys
import time
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from src.data_pipeline.eligibility import open_run
from src.data_pipeline.pipeline import make_connection,now,write_json
from src.data_pipeline.sources import BPI,digest_file
from src.dataset_qualification.receipt_probe import DOI
from .data import build


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True,type=Path)
    p.add_argument('--bpi-run',required=True)
    p.add_argument('--receipt-run',required=True)
    p.add_argument('--memory-gb',type=int,choices=range(1,9),default=3)
    p.add_argument('--threads',type=int,choices=range(1,9),default=2)
    p.add_argument('--bootstrap',type=int,choices=(100,200,500),default=200)
    p.add_argument('--prepare-only',action='store_true',help='Generate auditable model data only.')
    a=p.parse_args()
    root=a.root.resolve();begin=time.perf_counter()
    try:
        source,sr,sr_hash=open_run(root,'bpi',a.bpi_run,DOI,('items.parquet','events.parquet'))
        if sr.get('source',{}).get('sha256')!=BPI.digest:
            raise ValueError('Official BPI source fingerprint mismatch')
        if not re.fullmatch('[0-9a-f]{12}',a.receipt_run):
            raise ValueError('Expected 12-digit receipt qualification run ID')
        qr_path=root/'data'/'processed'/'receipt_qualification'/a.receipt_run/'receipt_qualification_report.json'
        qr=json.loads(qr_path.read_text(encoding='utf-8'))
        if (qr.get('status')!='qualification only, no training' or qr.get('bpi_run')!=a.bpi_run
            or qr.get('source_sha256')!=BPI.digest or qr.get('input_report_sha256')!=sr_hash
            or qr.get('items')!=sr['observed']['items'] or qr.get('events')!=sr['observed']['events']):
            raise ValueError('Receipt audit does not reconcile to BPI input')
        folder=root/'data'/'processed'/'receipt_models'/uuid4().hex[:12]
        print('Preparing fixed 90-day receipt cohort...',flush=True)
        conn=make_connection(folder,a.memory_gb,a.threads)
        try:
            prep=build(conn,source,sr['observed'],folder)
        finally:
            conn.close()
        dataset=folder/prep['file']
        codefiles=[Path(__file__),Path(__file__).with_name('data.py'),Path(__file__).with_name('experiment.py'),
                   Path(__file__).parents[1]/'model_training'/'models.py',
                   Path(__file__).parents[1]/'model_training'/'data.py',
                   Path(__file__).parents[1]/'model_data'/'common.py']
        prep|={'created_at_utc':now(),'status':'prepared conditional data; no deployment approval',
               'bpi_run':a.bpi_run,'receipt_run':a.receipt_run,'input_report_sha256':sr_hash,
               'receipt_report_sha256':digest_file(qr_path),'source_sha256':BPI.digest,
               'source_parquet_sha256':{x:digest_file(source/x) for x in ('items.parquet','events.parquet')},
               'file_sha256':digest_file(dataset),
               'code_sha256':{str(x.relative_to(Path(__file__).parents[1])):digest_file(x) for x in codefiles}}
        write_json(folder/'receipt_model_data_report.json',prep)
        for row in prep['partitions']:
            print(row['partition'],row['items'],'rows; bins',row['within30'],row['after30_within60'],row['after60_within90'],flush=True)
        if a.prepare_only:
            print('Preparation only:',folder/'receipt_model_data_report.json',flush=True);return 0
        print('Training conditional duration and ordered horizon candidates on CPU...',flush=True)
        import duckdb
        from threadpoolctl import threadpool_limits
        from .experiment import run
        with duckdb.connect() as conn:
            conn.execute(f"SET threads={a.threads}; SET memory_limit='{a.memory_gb}GB'")
            frame=conn.execute('SELECT * FROM read_parquet(?)',[str(dataset)]).df()
        if len(frame)!=prep['model_rows'] or digest_file(dataset)!=prep['file_sha256']:
            raise ValueError('Model data identity mismatch')
        with threadpool_limits(limits=a.threads):
            result=run(frame,folder,a.threads,a.bootstrap)
        result|={'created_at_utc':now(),'run_id':folder.name,
                 'bpi_run':a.bpi_run,'receipt_run':a.receipt_run,
                 'model_data_report_sha256':digest_file(folder/'receipt_model_data_report.json'),
                 'selection_frozen_sha256':digest_file(folder/'selection_frozen.json'),
                 'experimental_bundle_sha256':digest_file(folder/'receipt_experimental.joblib'),
                 'packages':{m:version(m) for m in ('numpy','pandas','scipy','scikit-learn','duckdb','catboost','xgboost-cpu','lightgbm','joblib')},
                 'hardware':{'platform':platform.platform(),'threads':a.threads,'duckdb_memory_limit_gb':a.memory_gb,'gpu_used':False},
                 'elapsed_seconds':round(time.perf_counter()-begin,2),
                 'conditional_definition':prep['definition'],'limitations':prep['limitations'],
                 'test_use':'New target and frozen roles on previously inspected BPI raw source; no independent external validation; test metrics not used for selection.'}
        write_json(folder/'phase4d_report.json',result)
        print('Phase 4D experimental run complete:',folder/'phase4d_report.json',flush=True)
        print('No API model promoted. Share only the two aggregate JSON reports.',flush=True)
    except Exception as exc:
        print('Phase 4D stopped:',exc,file=sys.stderr)
        print('No API model promoted.',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
