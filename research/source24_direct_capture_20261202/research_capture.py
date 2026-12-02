#!/usr/bin/env python3
"""One predeclared 45-minute direct-IB research capture, never production input."""
from __future__ import annotations
import argparse,collections,datetime,fcntl,hashlib,json,os,signal,stat,threading,time
from pathlib import Path
from capture_engine import capture_one, validate_isolated_client_id

SCHEMA='heptatrader.direct-ib-research-events.v1'
MAX_FILE_BYTES=16*1024*1024
SEGMENT_SECONDS=900
TOTAL_SECONDS=2700
MAX_RECORD_BYTES=8192

def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def digest(b):return hashlib.sha256(b).hexdigest()
def utc(ms):return datetime.datetime.fromtimestamp(ms/1000,datetime.timezone.utc).isoformat()
def exclusive(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
 with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())

class ResearchJournal:
 def __init__(self,root,protocol,expected_account,period_path,period_sha):
  self.root=root;self.protocol=protocol;self.protocol_sha256=digest(canonical(protocol))
  self.expected_account=expected_account;self.period_path=period_path;self.period_sha=period_sha
  self.lock=threading.RLock();self.failed=None;self.account_verified=False;self.closed=False
  self.started_ms=time.time_ns()//1_000_000;self.started_mono=time.monotonic();self.deadline=self.started_mono+TOTAL_SECONDS
  self.segment=-1;self.stream=None;self.prefixes=[];self.last_wall=self.started_ms
  self.total_counts=collections.Counter();self.next_sample=self.started_mono;self.next_heartbeat=self.started_mono
  self.last_quote_t=-1;self.quote_count=0;self.first_quote_t=None;self.last_quote=None
  self._open(0)

 def _stamp(self):
  wall=time.time_ns()//1_000_000
  if wall<self.last_wall:raise ValueError('RESEARCH_WALL_CLOCK_REVERSED')
  self.last_wall=wall;return wall

 def _write(self,kind,data,*,final=False):
  at=self._stamp()
  if kind=='QUOTE_SAMPLE':data={**data,'known_at_ms':at}
  body={'schema':SCHEMA,'sequence':self.seq,'previous':self.previous,'at_ms':at,'kind':kind,'data':data}
  record={**body,'sha256':digest(canonical(body))};raw=canonical(record)+b'\n'
  limit=MAX_FILE_BYTES if final else MAX_FILE_BYTES-65536
  if len(raw)>MAX_RECORD_BYTES or self.byte_count+len(raw)>limit:raise ValueError('RESEARCH_SEGMENT_HARD_BYTE_LIMIT')
  view=memoryview(raw)
  while view:
   written=os.write(self.stream.fileno(),view)
   if written<=0:raise OSError('RESEARCH_SHORT_WRITE')
   view=view[written:]
  self.file_hash.update(raw);self.byte_count+=len(raw);self.seq+=1;self.previous=record['sha256']
  self.counts[kind]+=1;self.total_counts[kind]+=1
  return record

 def _open(self,index):
  self.segment=index;self.path=self.root/f'segment-{index:02d}.jsonl'
  fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
  self.stream=os.fdopen(fd,'wb',buffering=0);self.file_hash=hashlib.sha256();self.byte_count=0;self.seq=0;self.previous='0'*64;self.counts=collections.Counter()
  self._write('HEADER',{'source':'DIRECT_IB_RESEARCH','execution_domain':'PAPER','instrument':'EUR.USD','protocol_sha256':self.protocol_sha256,'period_sha256':self.period_sha,'segment_index':index,'planned_from_ms':self.started_ms+index*900000,'planned_to_ms':self.started_ms+(index+1)*900000,'previous_segment_file_sha256':self.prefixes[-1]['sha256'] if self.prefixes else None,'broker_timestamp_proven':False,'production_admitted':False,'order_sends':0})

 def _seal(self,reason):
  if self.stream is None:return
  self._write('END',{'reason':reason,'order_sends':0,'history_deleted':False,'callback_log_failure':self.failed},final=True)
  os.fsync(self.stream.fileno());self.stream.close();self.stream=None
  captured=self.path.read_bytes()
  receipt={'index':self.segment,'path':str(self.path),'sha256':digest(captured),'bytes':len(captured),'chain_head':self.previous,'records':self.seq,'counts':dict(self.counts),'reason':reason,'protocol_sha256':self.protocol_sha256,'stream_digest_matches_file':digest(captured)==self.file_hash.hexdigest()}
  exclusive(self.root/f'segment-{self.segment:02d}.receipt.json',canonical(receipt)+b'\n');self.prefixes.append(receipt)

 def _rotate(self):
  target=min(2,max(0,int((time.monotonic()-self.started_mono)//SEGMENT_SECONDS)))
  while target>self.segment:
   self._seal('PREDECLARED_SEGMENT_BOUNDARY_SESSION_CONTINUES');self._open(self.segment+1)

 def event(self,kind,data):
  with self.lock:
   if self.closed or self.failed:return
   try:self._rotate();self._write(kind,data)
   except Exception as e:self.failed=type(e).__name__+':'+str(e)[:180]

 def accounts(self,raw):
  names=[x.strip() for x in raw.split(',') if x.strip()]
  with self.lock:
   self.event('MANAGED_ACCOUNTS_CALLBACK',{'accounts':names,'exact_period_account_match':set(names)=={self.expected_account}})
   if set(names)!={self.expected_account}:self.failed='RESEARCH_ACCOUNT_IDENTITY_MISMATCH'
   else:self.account_verified=True

 def pulse(self,quotes,farm):
  with self.lock:
   if self.failed:raise ValueError(self.failed)
   self._rotate();now_mono=time.monotonic()
   if now_mono<self.next_sample:return
   self.next_sample=now_mono+1.0
   if digest(self.period_path.read_bytes())!=self.period_sha:
    self.failed='RESEARCH_PERIOD_CHANGED';raise ValueError(self.failed)
   at=self._stamp();q=quotes.evidence(at)
   stable=(farm.ready.is_set() and farm.hard_failure is None and time.monotonic()-farm.ready_since>=0.5)
   accepted=(q is not None and q['oldest_leg_age_ms']<5000 and stable and self.account_verified and quotes.data_type==1)
   if accepted:
    t=max(q['bid_callback_at_ms'],q['ask_callback_at_ms'])
    if t>self.last_quote_t and self.started_ms<=t<=at and now_mono<self.deadline:
     payload={**q,'t':t,'known_at_ms':at,'market_data_type':1,'farm_generation':farm.generation,'farm':farm.farm_id,'source':'DIRECT_IB_RESEARCH','exact_period_account_match':True,'production_admitted':False}
     record=self._write('QUOTE_SAMPLE',payload);self.last_quote_t=t;self.quote_count+=1
     if self.first_quote_t is None:self.first_quote_t=t
     self.last_quote={**record['data'],'source_receipt':record['sha256']}
   if now_mono>=self.next_heartbeat:
    self.next_heartbeat=now_mono+5
    self._write('HEARTBEAT',{'phase':farm.phase,'generation':farm.generation,'hard_failure':farm.hard_failure,'market_data_type':quotes.data_type,'exact_period_account_match':self.account_verified,'fresh_pair_at_check':bool(accepted),'quote_samples':self.quote_count})
    os.fsync(self.stream.fileno());self.progress()

 def progress(self):
  out={'schema':'heptatrader.direct-ib-research-progress.v1','protocol_sha256':self.protocol_sha256,'started_at_ms':self.started_ms,'planned_end_at_ms':self.started_ms+TOTAL_SECONDS*1000,'at_ms':self.last_wall,'segment_index':self.segment,'segment_bytes':self.byte_count,'quote_samples':self.quote_count,'first_quote_t':self.first_quote_t,'last_quote_t':self.last_quote_t,'callback_counts':dict(self.total_counts),'sealed_segments':self.prefixes,'failure':self.failed,'order_sends':0,'production_admitted':False}
  temp=self.root/'progress.tmp';temp.write_bytes(canonical(out)+b'\n');os.replace(temp,self.root/'progress.json')

 def finish(self,result,exception=None):
  with self.lock:
   if exception:self.failed=self.failed or exception
   reason='PLANNED_CAPTURE_COMPLETE' if result and result.get('research_loop_reached_deadline') and not self.failed and not exception else 'CAPTURE_ENDED_EARLY'
   self._seal(reason);self.closed=True
   receipt={'schema':'heptatrader.direct-ib-research-receipt.v1','protocol_sha256':self.protocol_sha256,'started_at_ms':self.started_ms,'planned_end_at_ms':self.started_ms+TOTAL_SECONDS*1000,'ended_at_ms':time.time_ns()//1_000_000,'elapsed_seconds':time.monotonic()-self.started_mono,'reason':reason,'failure':self.failed,'segments':self.prefixes,'callback_counts':dict(self.total_counts),'quote_samples':self.quote_count,'first_quote_t':self.first_quote_t,'last_quote_t':self.last_quote_t,'engine_result':result,'order_sends':0,'production_admitted':False,'independent_model_efficacy_samples':False}
   exclusive(self.root/'capture-receipt.json',canonical(receipt)+b'\n');self.progress();return receipt

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);ap.add_argument('--sdk',type=Path,required=True);ap.add_argument('--client-id',type=int,required=True);a=ap.parse_args()
 if os.geteuid()==0:raise ValueError('USER_ONLY')
 os.umask(0o077);h=Path.home();validate_isolated_client_id(a.client_id,h)
 period_path=h/'.config/heptatrader/pnl-period.json';raw=period_path.read_bytes();period=json.loads(raw)
 if period.get('execution_domain')!='PAPER' or not str(period.get('account','')).startswith('DU'):raise ValueError('PAPER_PERIOD_REQUIRED')
 a.output.mkdir(mode=0o700,parents=False,exist_ok=False)
 if a.output.resolve()!=a.output.absolute():raise ValueError('OUTPUT_ALIAS_REFUSED')
 fd=os.open(a.output/'capture.lock',os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
 code=Path(__file__).parent
 protocol={'schema':'heptatrader.direct-ib-research-protocol.v1','source':'DIRECT_IB_RESEARCH','instrument':'EUR.USD','execution_domain':'PAPER','total_seconds':TOTAL_SECONDS,'segments':3,'segment_seconds':SEGMENT_SECONDS,'segment_max_bytes':MAX_FILE_BYTES,'sample_policy':'FIXED_1_SECOND_CHECK_EMIT_ONLY_NEW_REAL_CALLBACK_PAIR','strict_leg_max_age_ms':5000,'min_farm_stable_seconds':0.5,'raw_callbacks_retained':['price','size','string','generic','type','tick_request_parameters','errors','next_valid_id','managed_accounts','connection_closed'],'client_id':a.client_id,'period_sha256':digest(raw),'period_account_sha256':digest(period['account'].encode()),'code_sha256':{n:digest((code/n).read_bytes()) for n in ['research_capture.py','capture_engine.py']},'sdk_file_sha256':{n:digest((a.sdk/'ibapi'/n).read_bytes()) for n in ['client.py','wrapper.py','contract.py','connection.py','comm.py','decoder.py','server_versions.py']},'planned_without_outcomes':True,'reconnects':0,'resubscriptions':0,'write_operations_allowed':['NEW_RESEARCH_FILES_ONLY'],'order_operations_allowed':[],'production_input_admitted':False,'market_quote_time_basis':'LOCAL_REAL_CALLBACK_TIME_NOT_BROKER_EXCHANGE_TIME','primary_horizon_seconds':300,'primary_endpoint_tolerance_ms':5000,'path_gap_max_ms':30000,'history_points':[6,24],'history_thinning_ms':10000,'overlapping_rows_are_not_independent':True}
 exclusive(a.output/'protocol.json',canonical(protocol)+b'\n')
 j=ResearchJournal(a.output,protocol,period['account'],period_path,digest(raw))
 print(json.dumps({'capture_started':True,'output':str(a.output),'started_utc':utc(j.started_ms),'planned_end_utc':utc(j.started_ms+TOTAL_SECONDS*1000),'protocol_sha256':j.protocol_sha256,'source_sha256':protocol['code_sha256']}),flush=True)
 result=None;error=None
 def interrupted(*_):raise KeyboardInterrupt('RESEARCH_CAPTURE_INTERRUPTED')
 signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
 try:result=capture_one(a.client_id,a.sdk,TOTAL_SECONDS,observer=j)
 except BaseException as e:error=type(e).__name__+':'+str(e)[:180]
 finally:
  receipt=j.finish(result,error);os.close(fd)
  print(json.dumps({k:v for k,v in receipt.items() if k!='engine_result'}),flush=True)
 return 0 if receipt['reason']=='PLANNED_CAPTURE_COMPLETE' else 2

if __name__=='__main__':raise SystemExit(main())
