"""Cross-process forecast batch cache and provider retry window."""
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import time

import pandas as pd
import requests


@contextmanager
def file_lock(path):
    # OS locks are released even when a service exits unexpectedly.
    with path.open('a+b') as handle:
        if handle.tell()==0:handle.write(b'0');handle.flush()
        handle.seek(0)
        if os.name=='nt':
            import msvcrt
            while True:
                try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1);break
                except OSError:time.sleep(.05)
        else:
            import fcntl
            fcntl.flock(handle,fcntl.LOCK_EX)
        try:yield
        finally:
            handle.seek(0)
            if os.name=='nt':msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(handle,fcntl.LOCK_UN)


def retry_seconds(error, now):
    response=getattr(error,'response',None)
    value=response.headers.get('Retry-After','') if response is not None else ''
    try:return max(1,float(value))
    except ValueError:
        try:return max(1,parsedate_to_datetime(value).timestamp()-now)
        except (TypeError,ValueError):return 300 if response is not None and response.status_code==429 else 60


def service_message(error):
    response=getattr(error,'response',None)
    if response is not None and response.status_code==429:
        return '气象服务请求频率受限'
    return '暂时无法连接气象服务'


class ForecastStore:
    def __init__(self,path,wall_clock=time.time,max_age=3600):
        self.path=Path(path);self.path.mkdir(parents=True,exist_ok=True)
        self.clock=wall_clock;self.max_age=max_age

    def fetch(self,points,fetch,validate,ttl,force=False):
        key=sha256(repr(points).encode()).hexdigest()[:20]
        data=self.path/f'{key}.parquet';meta=self.path/f'{key}.json'
        with file_lock(self.path/f'{key}.lock'):
            now=self.clock();record={};frame=None
            if meta.exists():
                try:record=json.loads(meta.read_text(encoding='utf-8'))
                except (OSError,ValueError):pass
            if data.exists():
                try:frame=pd.read_parquet(data);validate(frame)
                except (OSError,ValueError,KeyError):frame=None
            age=max(0,now-record.get('saved_at',-1e12))
            cooling=record.get('retry_at',0)>now
            if frame is not None and age<(30 if force else ttl) and not cooling:
                return frame,'shared_cache',age
            if not cooling:
                try:
                    fresh=fetch(points);validate(fresh)
                except requests.RequestException as exc:
                    record.update(retry_at=now+retry_seconds(exc,now),error=service_message(exc))
                    meta.write_text(json.dumps(record),encoding='utf-8')
                else:
                    fresh.to_parquet(data,index=False)
                    meta.write_text(json.dumps({'saved_at':now}),encoding='utf-8')
                    return fresh,'fresh',0
            if frame is not None and age<=self.max_age:
                return frame,'cached_after_error',age
            seconds=max(1,int(record.get('retry_at',now+60)-now))
            raise ValueError(f"{record.get('error','气象预报尚未就绪')}，{seconds} 秒后可重试。")
