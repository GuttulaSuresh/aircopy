"""Edge-send benchmark: text latency, 100 MB push, clipboard-sync tick (run from the repo root: python bench/bench_edge.py)."""
import asyncio, os, sys, time, statistics, tempfile, json
sys.path.insert(0,'.')
from aircopy.app import Agent
from aircopy.config import Config
from aircopy.clipboard.item import ClipItem
from tests.integration.conftest import free_port, wait_port
async def main():
    tmp=tempfile.mkdtemp(); ags=[]
    for n in "AB":
        c=Config.load(os.path.join(tmp,n)); c.device_name=n; c.peer_port,c.local_port=free_port(),free_port(); c.transfer.receive_dir=os.path.join(tmp,n,'recv')
        a=Agent(c,clipboard='memory',camera=False,keys=False,discovery=False,overlay=False,dev=True,bind_host='127.0.0.1',edge=False)
        t=asyncio.create_task(a.run()); await wait_port(c.peer_port); await wait_port(c.local_port); ags.append((a,t))
    (A,_),(B,_)=ags
    w=A.pairing.open_window(); await B.join('127.0.0.1',A.cfg.peer_port,w.code)
    bid=B.identity.device_id; out={}
    lat=[]
    for i in range(40):
        txt=f"edge text {i}"; t=time.perf_counter()
        await A.coordinator.grab(trigger='edge',item=ClipItem.from_text(txt),only_device=bid,auto_drop=True)
        while (B.clipboard.read() or ClipItem('text')).text!=txt: await asyncio.sleep(0.0005)
        lat.append((time.perf_counter()-t)*1000)
    out['edge_text_drop_to_target_clipboard_ms_p50']=round(statistics.median(lat),2); out['p95']=round(sorted(lat)[int(len(lat)*.95)],2)
    f=os.path.join(tmp,'big.bin'); open(f,'wb').write(os.urandom(100*1024*1024))
    t=time.perf_counter(); await A.coordinator.grab(trigger='edge',item=ClipItem.from_paths([f]),only_device=bid,auto_drop=True)
    dest=os.path.join(tmp,'B','recv','big.bin')
    while not os.path.exists(dest): await asyncio.sleep(0.01)
    dt=time.perf_counter()-t; out['edge_file_100MB_s']=round(dt,2); out['MBps']=round(100/dt,1)
    B.cfg.edge.clipboard_sync=A.cfg.edge.clipboard_sync=True
    await A.coordinator.ping_all(); s=[]
    for i in range(20):
        A.clipboard.write(ClipItem.from_text(f"sync {i}")); t=time.perf_counter(); await A.clipsync.tick(); s.append((time.perf_counter()-t)*1000)
    out['sync_tick_send_ms_p50']=round(statistics.median(s),2)
    print(json.dumps(out))
    for a,t in ags: a.request_stop()
    await asyncio.gather(*(t for _,t in ags))
asyncio.run(main())
