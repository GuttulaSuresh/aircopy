"""Latency/throughput benchmark: two agents over loopback (run from the repo root: python bench/bench_transfer.py)."""
import asyncio, time, statistics, os, sys, tempfile, json
try:
    import resource  # Unix only
except ImportError:
    resource = None
sys.path.insert(0, '.')
from tests.hands import PINCH, OPEN_PALM
from aircopy.gestures.classifier import classify, palm_center, palm_size
from aircopy.gestures.state_machine import GestureStateMachine
from aircopy.gestures.types import HandObservation
from aircopy.config import GestureSettings, Config
from aircopy.security.crypto import SessionCipher, random_nonce
from aircopy.clipboard.item import ClipItem
from tests.integration.conftest import free_port, wait_port
from aircopy.app import Agent

def pct(xs, p): xs=sorted(xs); return xs[min(len(xs)-1,int(len(xs)*p))]
out = {}
# classifier
hands=[PINCH(), OPEN_PALM()]; N=20000
t=time.perf_counter()
for i in range(N): classify(hands[i%2])
out['classify_us'] = (time.perf_counter()-t)/N*1e6
sm=GestureStateMachine(GestureSettings()); t=time.perf_counter(); ts=0
for i in range(N):
    lm=hands[(i//10)%2]; g,c,_=classify(lm); ts+=1/30
    sm.update(HandObservation(True,g,c,lm,palm_center(lm),palm_size(lm),timestamp=ts))
out['classify_plus_sm_us'] = (time.perf_counter()-t)/N*1e6
# crypto throughput
link=random_nonce(); a=SessionCipher.derive(link,random_nonce(),random_nonce(),is_client=True)
buf=os.urandom(1024*1024); t=time.perf_counter()
for _ in range(200): a.encrypt(buf)
out['aes_gcm_MBps'] = 200/(time.perf_counter()-t)

async def agents(tmp):
    res=[]
    for n in "AB":
        cfg=Config.load(os.path.join(tmp,n)); cfg.device_name=n; cfg.peer_port,cfg.local_port=free_port(),free_port()
        cfg.transfer.receive_dir=os.path.join(tmp,n,'recv'); cfg.transfer.auto_copy_selection=False
        ag=Agent(cfg,clipboard='memory',camera=False,keys=False,discovery=False,overlay=False,dev=True,bind_host='127.0.0.1')
        task=asyncio.create_task(ag.run()); await wait_port(cfg.peer_port); await wait_port(cfg.local_port); res.append((ag,task))
    return res

async def main():
    tmp=tempfile.mkdtemp()
    (A,ta),(B,tb)=await agents(tmp)
    w=A.pairing.open_window(); await B.join('127.0.0.1',A.cfg.peer_port,w.code)
    peerB=A.trust.get(B.identity.device_id)
    # handshake + ping round trip (new connection each time, as v0.1 does)
    lat=[]
    for _ in range(200):
        t=time.perf_counter(); await A.coordinator._request(peerB,{'type':'ping'}); lat.append((time.perf_counter()-t)*1000)
    out['connect_handshake_ping_ms_p50']=statistics.median(lat); out['..p95']=pct(lat,.95)
    # same channel reused: ping only
    ch=await A.coordinator._channel(peerB); lat2=[]
    for _ in range(200):
        t=time.perf_counter(); await ch.send({'type':'ping'}); await ch.recv(5); lat2.append((time.perf_counter()-t)*1000)
    await ch.close()
    out['persistent_ping_ms_p50']=statistics.median(lat2); out['persistent_ping_ms_p95']=pct(lat2,.95)
    # grab (small text) -> offer acked; then drop -> clipboard written
    g=[]; d=[]
    for i in range(30):
        A.clipboard.write(ClipItem.from_text(f"hello {i}"))
        t=time.perf_counter(); r=await A.coordinator.grab(trigger='api'); g.append((time.perf_counter()-t)*1000)
        t=time.perf_counter(); r2=await B.coordinator.drop(trigger='api'); d.append((time.perf_counter()-t)*1000)
        await asyncio.sleep(0.05)
    out['grab_to_offer_acked_ms_p50']=statistics.median(g); out['drop_inline_ms_p50']=statistics.median(d)
    # 50 MB file pull
    f=os.path.join(tmp,'big.bin'); open(f,'wb').write(os.urandom(50*1024*1024))
    A.clipboard.write(ClipItem.from_paths([f])); await A.coordinator.grab(trigger='api')
    t=time.perf_counter(); r=await B.coordinator.drop(trigger='api'); dt=time.perf_counter()-t
    out['file_50MB_s']=dt; out['file_MBps']=50/dt; out['file_ok']=r['ok']
    if resource:
        out['rss_two_agents_plus_test_MB']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
    for ag,t in ((A,ta),(B,tb)): ag.request_stop()
    await asyncio.gather(ta,tb)
asyncio.run(main())
print(json.dumps({k:(round(v,3) if isinstance(v,float) else v) for k,v in out.items()},indent=1))
