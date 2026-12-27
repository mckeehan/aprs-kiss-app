"""A simulated TNC for the radio test; nothing goes on the air: a terminal session (N2CALL) that sends text without end,
and a frame to repeat every 3.5 s (N1CALL-1). From the project's folder:

    python prototype/simulated_tnc.py events.jsonl [address to listen on, 127.0.0.1 if left out]
"""
import argparse,asyncio,json,sys,time
sys.path[:0]=['src','tests']
import fake_tnc as F
from fake_tnc import ax25,session,A
OUT=open(sys.argv[1],'w',buffering=1)
def log(**k): OUT.write(json.dumps(dict(t=time.time(),**k))+'\n')
class Sim(F.FakeTnc):
    sent={}
    async def client(self,r,w):
        self.started=getattr(self,'started',False)
        if not self.started: self.started=True; asyncio.ensure_future(self.digi()); asyncio.ensure_future(self.term())
        await super().client(r,w)
    async def digi(self):
        n=0
        while True:
            await asyncio.sleep(3.5); n+=1; info=f'>test {n}'
            self.sent[info]=time.perf_counter(); log(e='digi_out',n=n)
            await self.send_to_client(ax25.Frame(A('APRS'),A('N1CALL-1'),[A('WIDE1-1')],info.encode()))
    async def term(self):
        await asyncio.sleep(8); line=('The quick brown fox jumps over the lazy dog 0123456789 '*4)[:200]+'\r'
        async def send(raw):
            f=ax25.Frame.decode(raw); log(e='out',kind=f.monitor()[:60]); await self.send_to_client(f)
        s=session.Session(A('N2CALL'),A('N0CALL-7'),[],send,lambda t:None,lambda st,why:log(e='state',state=st,why=why))
        old=s._t1_expired
        def expired(): log(e='t1'); old()
        s._t1_expired=expired; self.file_session=s; s.connect(); acked=0
        while True:
            await asyncio.sleep(.25)
            if s.state=='connected' and len(s._queue)<10: s.send_text(line*20)
    async def handle_from_client(self,f):
        info=f.info.decode('latin-1') if f.is_ui else ''
        if info in self.sent: log(e='digi_back',ms=(time.perf_counter()-self.sent.pop(info))*1e3); return
        if f.is_ui: return
        log(e='in',kind=f.monitor()[:60],nr=f.nr)
        if self.file_session: self.file_session.handle(f)
a=argparse.Namespace(port=8971,mycall='N0CALL-7',bbs='N3CALL',interval=9,tak=False,message_every=0,scene=False,send_file=0)
async def main():
    s=Sim(a); srv=await asyncio.start_server(s.client,sys.argv[2] if len(sys.argv)>2 else '127.0.0.1',a.port)
    async with srv: await srv.serve_forever()
asyncio.run(main())
