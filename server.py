from __future__ import annotations
import os,json,time,uuid,hashlib,asyncio,logging,re,sqlite3
from collections import deque
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any
import httpx
from fastapi import FastAPI,HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel,Field

logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"));log=logging.getLogger("ndr")
DB=Path(os.getenv("DB_PATH","data/pilot.sqlite3"));DB.parent.mkdir(parents=True,exist_ok=True)
def db():
 c=sqlite3.connect(DB,timeout=20);c.row_factory=sqlite3.Row;return c
with db() as c:
 c.executescript("""CREATE TABLE IF NOT EXISTS shipments(awb TEXT PRIMARY KEY,payload TEXT NOT NULL,status TEXT DEFAULT 'open',updated TEXT DEFAULT CURRENT_TIMESTAMP);CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY,awb TEXT,state TEXT NOT NULL,messages TEXT NOT NULL,status TEXT DEFAULT 'active',reminder INTEGER DEFAULT 0,replied INTEGER DEFAULT 0,created TEXT DEFAULT CURRENT_TIMESTAMP);CREATE TABLE IF NOT EXISTS timeline(id INTEGER PRIMARY KEY AUTOINCREMENT,awb TEXT,kind TEXT,detail TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);CREATE TABLE IF NOT EXISTS actions(action_id TEXT PRIMARY KEY,awb TEXT,action TEXT,payload_hash TEXT,idempotency_key TEXT,status TEXT,response TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);""")
def event(awb,kind,detail=None):
 with db() as c:c.execute("INSERT INTO timeline(awb,kind,detail) VALUES(?,?,?)",(awb,kind,json.dumps(detail or {})))
class Limiter:
 def __init__(self,n=28):self.n=n;self.calls=deque();self.lock=asyncio.Lock()
 async def wait(self):
  while True:
   async with self.lock:
    now=time.monotonic()
    while self.calls and now-self.calls[0]>=60:self.calls.popleft()
    if len(self.calls)<self.n:self.calls.append(now);return
    delay=60-(now-self.calls[0])
   await asyncio.sleep(max(.05,delay))
class TMS:
 def __init__(self,key):
  if not key:raise ValueError("TMS API key missing")
  self.base=os.getenv("TMS_BASE_URL","https://d2fx6o52qv8n2b.cloudfront.net").rstrip("/")
  self.http=httpx.AsyncClient(base_url=self.base,timeout=20,headers={"Authorization":"Bearer "+key,"Accept":"application/json","User-Agent":"dellivery-ndr-rescue/1.0"})
  self.limiter=Limiter(int(os.getenv("TMS_RPM","28")))
 async def __aenter__(self):return self
 async def __aexit__(self,*args):await self.http.aclose()
 async def req(self,method,path,params=None,payload=None,key=None):
  for attempt in range(5):
   await self.limiter.wait()
   try:r=await self.http.request(method,path,params=params,json=payload,headers={"Idempotency-Key":key} if key else {})
   except (httpx.TimeoutException,httpx.NetworkError):
    if attempt==4:raise HTTPException(502,"TMS network timeout")
    await asyncio.sleep(min(8,.5*2**attempt));continue
   if r.status_code==429 or r.status_code>=500:
    if attempt==4:raise HTTPException(502,"TMS retry budget exhausted")
    try:delay=float(r.headers.get("Retry-After",""))
    except ValueError:delay=min(8,.5*2**attempt)
    await asyncio.sleep(max(0,delay));continue
   if not r.is_success:raise HTTPException(502,"TMS rejected request ("+str(r.status_code)+")")
   return r.json() if r.content else {}
  raise HTTPException(502,"TMS retry budget exhausted")
 async def shipment(self,awb):return await self.req("GET","/v1/shipments/"+awb)
 async def ndrs(self):
  page=1;seen=set()
  while page and page not in seen:
   seen.add(page);data=await self.req("GET","/v1/ndr",{"status":"open","page":page,"per_page":50})
   items=data.get("items",data.get("data",[])) if isinstance(data,dict) else []
   for item in items:yield item
   meta=data.get("pagination",{}) if isinstance(data,dict) else {}
   page=meta.get("next_page") or (page+1 if len(items)==50 else None)
 async def write(self,awb,action,payload,action_id):
  digest=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
  idem=hashlib.sha256((awb+":"+action+":"+action_id).encode()).hexdigest()
  with db() as c:
   row=c.execute("SELECT * FROM actions WHERE action_id=?",(action_id,)).fetchone()
   if row:
    if row["payload_hash"]!=digest:raise HTTPException(409,"Action ID reused with different payload")
    if row["status"]=="completed":return json.loads(row["response"] or "{}")
   else:c.execute("INSERT INTO actions(action_id,awb,action,payload_hash,idempotency_key,status) VALUES(?,?,?,?,?,'pending')",(action_id,awb,action,digest,idem))
  paths={"reattempt":f"/v1/shipments/{awb}/reattempt","address":f"/v1/shipments/{awb}/address","prepaid":f"/v1/shipments/{awb}/payment-mode","rto":f"/v1/shipments/{awb}/rto"}
  result=await self.req("POST",paths[action],payload,key=idem)
  with db() as c:c.execute("UPDATE actions SET status='completed',response=? WHERE action_id=?",(json.dumps(result),action_id))
  event(awb,"tms."+action,{"action_id":action_id});return result

LANG={
"en":{"start":"Hi! Your delivery attempt was unsuccessful. Would you like another attempt? Reply with a preferred date and time, or tell us if the address needs correction.","slot":"Please share a date (YYYY-MM-DD) and time slot, for example 2026-12-29 morning.","confirm":"Please confirm: schedule another delivery for {date}, {slot}? Reply YES or NO.","address":"Please send your complete corrected address, six-digit PIN code and a nearby landmark. We will check serviceability before updating it.","prepaid":"Would you like to switch this COD order to prepaid? Reply YES to request the change.","done":"Thank you. Your request has been recorded.","refuse":"Understood. We will record that you do not want another delivery attempt.","stop":"You are opted out of delivery messages. We will stop messaging you.","reminder":"Just checking in: would you still like to arrange delivery? Reply STOP to opt out.","abuse":"I’m here to help with your delivery. I’ll close this chat now."},
"hi":{"start":"नमस्ते! आपकी डिलीवरी नहीं हो पाई। क्या आप दोबारा डिलीवरी चाहते हैं? कृपया तारीख और समय बताएं या पता सुधारने के लिए लिखें।","slot":"कृपया तारीख YYYY-MM-DD और समय स्लॉट भेजें।","confirm":"पुष्टि करें: {date}, {slot} पर दोबारा डिलीवरी? YES या NO लिखें।","address":"कृपया पूरा सही पता, छह अंकों का पिनकोड और नज़दीकी लैंडमार्क भेजें।","prepaid":"क्या आप इस COD ऑर्डर को प्रीपेड करना चाहते हैं? YES लिखें।","done":"धन्यवाद। आपका अनुरोध दर्ज किया गया है।","refuse":"ठीक है। दोबारा डिलीवरी नहीं करने का अनुरोध दर्ज किया गया है।","stop":"आपके संदेश बंद कर दिए गए हैं।","reminder":"क्या आप डिलीवरी फिर से शेड्यूल करना चाहेंगे? बंद करने के लिए STOP लिखें।","abuse":"मैं आपकी डिलीवरी में मदद के लिए हूँ। यह चैट बंद कर रहा हूँ।"},
"ta":{"start":"வணக்கம்! உங்கள் பொருளை வழங்க முடியவில்லை. மீண்டும் விநியோகம் செய்ய வேண்டுமா? விருப்பமான தேதி மற்றும் நேரத்தை அனுப்பவும் அல்லது முகவரியைத் திருத்தவும்.","slot":"தேதியை YYYY-MM-DD வடிவிலும் நேர இடைவெளியையும் அனுப்பவும்.","confirm":"{date}, {slot} நேரத்தில் மீண்டும் விநியோகம் செய்ய உறுதிப்படுத்தவும். YES அல்லது NO என பதிலளிக்கவும்.","address":"முழு சரியான முகவரி, ஆறு இலக்க அஞ்சல் குறியீடு மற்றும் அருகிலுள்ள அடையாளத்தைக் குறிப்பிடவும்.","prepaid":"இந்த COD ஆர்டரை முன்பணம் செலுத்தும் முறைக்கு மாற்ற விரும்புகிறீர்களா? YES என பதிலளிக்கவும்.","done":"நன்றி. உங்கள் கோரிக்கை பதிவு செய்யப்பட்டது.","refuse":"சரி. மீண்டும் விநியோகம் வேண்டாம் என்ற உங்கள் விருப்பம் பதிவு செய்யப்பட்டது.","stop":"செய்திகள் நிறுத்தப்பட்டன.","reminder":"மீண்டும் விநியோகம் வேண்டுமா? நிறுத்த STOP என அனுப்பவும்.","abuse":"உங்கள் விநியோகத்தில் உதவ விரும்புகிறேன். உரையாடலை முடிக்கிறேன்."},
"hinglish":{"start":"Hi! Delivery attempt fail ho gaya. Kya aap reattempt chahte hain? Preferred date/time bhejein ya address correction batayein.","slot":"Date YYYY-MM-DD aur time slot bhejein, jaise morning/evening.","confirm":"Confirm karein: {date}, {slot} par reattempt schedule karein? YES ya NO reply karein.","address":"Complete corrected address, 6 digit pincode aur nearby landmark bhejein.","prepaid":"Kya aap COD ko prepaid mein switch karna chahenge? YES reply karein.","done":"Thanks! Aapka request record kar diya gaya hai.","refuse":"Theek hai, reattempt nahi chahiye ye record kar diya hai.","stop":"Aap opt out ho gaye hain. Messages band rahenge.","reminder":"Delivery reattempt chahiye? Messages band karne ke liye STOP bhejein.","abuse":"Main delivery mein help ke liye hoon. Chat close kar raha hoon."}}
def langof(s):
 s=s.lower()
 return "ta" if re.search(r"[\u0B80-\u0BFF]",s) else "hi" if re.search(r"[\u0900-\u097F]",s) else "hinglish" if any(x in s for x in ["hai","nahi","kal","bhej","chahiye"]) else "en"
def new_state(reason,language):
 r=str(reason).upper();flow="address" if any(x in r for x in ["ADDRESS","PINCODE"]) else "prepaid" if "PAYMENT" in r else "refuse" if any(x in r for x in ["REFUS","NOT_ORDERED"]) else "reattempt"
 return {"flow":flow,"lang":language if language in LANG else "en","step":flow if flow in {"address","prepaid"} else "initial","outcome":{}}
def respond(st,text):
 t=text.strip();u=t.upper();m=LANG[st["lang"]]
 if u in {"STOP","UNSUBSCRIBE","CANCEL"}:st["step"]="closed";return m["stop"],"opt_out",{}
 if re.search(r"\b(idiot|stupid|fuck|bastard|moron)\b",t,re.I):st["step"]="closed";return m["abuse"],"closed",{}
 if st["step"]=="initial":
  if u in {"NO","REFUSE","NOT ORDERED"}:st["step"]="closed";return m["refuse"],"rto",{"reason":"customer refusal"}
  if any(x in u for x in ["ADDRESS","WRONG","PIN"]):st["flow"]="address";st["step"]="address";return m["address"],"active",{}
  if "PREPAID" in u:st["flow"]="prepaid";st["step"]="prepaid";return m["prepaid"],"active",{}
  st["step"]="slot"
 if st["step"]=="slot":
  match=re.search(r"(20\d\d-\d\d-\d\d)",t)
  if not match:return m["slot"],"active",{}
  d=match.group(1)
  try:
   if date.fromisoformat(d)<date.today():return m["slot"],"active",{}
  except ValueError:return m["slot"],"active",{}
  slot="morning" if "morning" in t.lower() else "evening" if "evening" in t.lower() else "afternoon"
  st["outcome"]={"action":"reattempt","date":d,"slot":slot};st["step"]="confirm"
  return m["confirm"].format(date=d,slot=slot),"active",{}
 if st["step"]=="confirm":
  if u in {"YES","Y","CONFIRM"}:st["step"]="closed";return m["done"],"confirmed",st["outcome"]
  if u in {"NO","N"}:st["step"]="slot";return m["slot"],"active",{}
  return m["confirm"].format(**st["outcome"]),"active",{}
 if st["step"]=="address":
  pin=re.search(r"\b\d{6}\b",t)
  if not pin:return m["address"],"active",{}
  st["outcome"]={"action":"address","address":t,"pincode":pin.group()};st["step"]="address_confirm"
  return "Please confirm this corrected address and PIN "+pin.group()+". Reply YES or NO.","active",{}
 if st["step"]=="address_confirm":
  if u=="YES":st["step"]="closed";return m["done"],"confirmed",st["outcome"]
  st["step"]="address";return m["address"],"active",{}
 if st["step"]=="prepaid":
  if u=="YES":st["step"]="closed";return m["done"],"confirmed",{"action":"prepaid"}
  st["step"]="closed";return "No change made. Thank you.","closed",{}
 return m["done"],"closed",{}
class Start(BaseModel):awb:str=Field(min_length=1,max_length=100);tms_api_key:str
class Msg(BaseModel):text:str=Field(min_length=1,max_length=3000)
class Takeover(BaseModel):note:str="Human agent takeover"
@asynccontextmanager
async def lifespan(app):yield
app=FastAPI(title="Dellivery NDR Rescue",version="1.0.0",lifespan=lifespan)
EVAL=os.getenv("ENABLE_EVAL_HOOKS","false").lower() in ("true","1","yes")
def getconv(cid):
 with db() as c:r=c.execute("SELECT * FROM conversations WHERE id=?",(cid,)).fetchone()
 if not r:raise HTTPException(404,"Conversation not found")
 return dict(r)
async def begin(awb,reason,language):
 st=new_state(reason,language);cid=str(uuid.uuid4());m=LANG[st["lang"]]
 first=m["address"] if st["flow"]=="address" else m["prepaid"] if st["flow"]=="prepaid" else m["refuse"] if st["flow"]=="refuse" else m["start"]
 with db() as c:c.execute("INSERT INTO conversations(id,awb,state,messages) VALUES(?,?,?,?)",(cid,awb,json.dumps(st),json.dumps([{"role":"agent","text":first}],ensure_ascii=False)))
 event(awb,"conversation.started",{"conversation_id":cid,"flow":st["flow"]})
 return {"conversation_id":cid,"messages":[{"text":first}]}
async def handle(cid,text):
 r=getconv(cid);st=json.loads(r["state"]);msgs=json.loads(r["messages"])
 if r["status"]!="active":return {"messages":[]}
 msgs.append({"role":"customer","text":text});out,status,outcome=respond(st,text);msgs.append({"role":"agent","text":out})
 if status=="confirmed" and outcome:
  try:
   async with TMS(os.getenv("TMS_API_KEY","")) as t:
    a=outcome["action"]
    if a=="reattempt":await t.write(r["awb"],a,{"date":outcome["date"],"slot":outcome["slot"]},cid+":"+a)
    elif a=="address":
     check=await t.req("GET","/v1/pincodes/"+outcome["pincode"])
     if not(check.get("serviceable") is True or check.get("data",{}).get("serviceable") is True):raise ValueError("Pincode not confirmed serviceable")
     await t.write(r["awb"],a,{"address":outcome["address"],"pincode":outcome["pincode"]},cid+":"+a)
    elif a=="prepaid":await t.write(r["awb"],a,{"payment_mode":"prepaid"},cid+":"+a)
  except Exception as e:
   status="human_takeover";out="I couldn't safely complete that update. Our operations team will review it.";msgs.append({"role":"agent","text":out});event(r["awb"],"writeback.failed",{"error":type(e).__name__})
 if status=="rto":
  try:
   async with TMS(os.getenv("TMS_API_KEY","")) as t:await t.write(r["awb"],"rto",outcome,cid+":rto")
  except Exception:status="human_takeover"
 if status=="opt_out":event(r["awb"],"customer.opt_out",{})
 with db() as c:c.execute("UPDATE conversations SET state=?,messages=?,status=?,replied=1 WHERE id=?",(json.dumps(st),json.dumps(msgs,ensure_ascii=False),status,cid))
 event(r["awb"],"conversation.message",{"conversation_id":cid,"status":status})
 return {"messages":[{"text":out}]}
@app.get("/health")
async def health():return {"status":"ok"}
@app.post("/api/conversations/{awb}/start")
async def ops_start(awb:str):
 with db() as c: row=c.execute("SELECT payload FROM shipments WHERE awb=?",(awb,)).fetchone()
 if not row: raise HTTPException(404,"Shipment not found. Run POST /api/ndr/sync first.")
 raw=json.loads(row["payload"]); sh=raw.get("shipment",raw); ndr=sh.get("ndr") or sh.get("latest_ndr") or raw.get("ndr") or raw
 cust=sh.get("customer") or raw.get("customer") or {}
 reason=ndr.get("reason_code") or sh.get("reason_code") or raw.get("reason_code")
 if not reason: raise HTTPException(422,"Shipment has no NDR reason code")
 return await begin(awb,reason,ndr.get("language") or cust.get("preferred_language") or "en")
@app.post("/api/eval/conversations")
async def eval_start(p:Start):
 if not EVAL:raise HTTPException(404,"Not found")
 async with TMS(p.tms_api_key) as t:raw=await t.shipment(p.awb)
 sh=raw.get("shipment",raw);ndr=sh.get("ndr") or sh.get("latest_ndr") or raw.get("ndr") or {};cust=sh.get("customer") or {}
 reason=ndr.get("reason_code") or sh.get("reason_code")
 if not reason:raise HTTPException(422,"Shipment has no NDR reason")
 return await begin(p.awb,reason,ndr.get("language") or cust.get("preferred_language") or "en")
@app.post("/api/eval/conversations/{cid}/messages")
async def eval_msg(cid:str,p:Msg):
 if not EVAL:raise HTTPException(404,"Not found")
 return await handle(cid,p.text)
@app.post("/api/ndr/sync")
async def sync():
 async with TMS(os.getenv("TMS_API_KEY","")) as t:
  n=0
  async for item in t.ndrs():
   awb=str(item.get("awb") or item.get("shipment_awb") or "")
   if awb:
    with db() as c:c.execute("INSERT INTO shipments(awb,payload) VALUES(?,?) ON CONFLICT(awb) DO UPDATE SET payload=excluded.payload,updated=CURRENT_TIMESTAMP",(awb,json.dumps(item)))
    event(awb,"ndr.received",{"reason_code":item.get("reason_code")});n+=1
 return {"synced":n}
@app.get("/api/shipments")
async def shipments():
 with db() as c:rows=c.execute("SELECT * FROM shipments ORDER BY updated DESC LIMIT 500").fetchall()
 return {"items":[{"awb":r["awb"],"status":r["status"],"payload":json.loads(r["payload"])} for r in rows]}
@app.get("/api/metrics")
async def metrics():
 with db() as c:
  total=c.execute("SELECT count(*) FROM shipments").fetchone()[0];contacted=c.execute("SELECT count(*) FROM conversations").fetchone()[0];resolved=c.execute("SELECT count(*) FROM conversations WHERE status='confirmed'").fetchone()[0]
 return {"total":total,"contacted":contacted,"resolved":resolved,"rescued_percent":round(100*resolved/contacted,1) if contacted else 0}
@app.post("/api/conversations/{cid}/messages")
async def send(cid:str,p:Msg):return await handle(cid,p.text)
@app.get("/api/conversations/{cid}")
async def conversation(cid:str):
 r=getconv(cid);return {"id":cid,"awb":r["awb"],"status":r["status"],"messages":json.loads(r["messages"])}
@app.post("/api/conversations/{cid}/takeover")
async def takeover(cid:str,p:Takeover):
 r=getconv(cid)
 with db() as c:c.execute("UPDATE conversations SET status='human_takeover' WHERE id=?",(cid,))
 event(r["awb"],"human.takeover",{"note":p.note});return {"status":"human_takeover"}
@app.post("/api/reminders/run")
async def reminders():
 with db() as c:rows=c.execute("SELECT * FROM conversations WHERE status='active' AND replied=0 AND reminder=0").fetchall()
 for r in rows:
  st=json.loads(r["state"]);msgs=json.loads(r["messages"]);msgs.append({"role":"agent","text":LANG[st["lang"]]["reminder"]})
  with db() as c:c.execute("UPDATE conversations SET messages=?,reminder=1 WHERE id=?",(json.dumps(msgs,ensure_ascii=False),r["id"]))
  event(r["awb"],"reminder.sent",{"conversation_id":r["id"]})
 return {"reminders_sent":len(rows)}
@app.get("/api/shipments/{awb}/timeline")
async def timeline(awb:str):
 with db() as c:rows=c.execute("SELECT kind,detail,at FROM timeline WHERE awb=? ORDER BY id",(awb,)).fetchall()
 return [{"kind":x["kind"],"detail":json.loads(x["detail"]),"at":x["at"]} for x in rows]
@app.get("/",response_class=HTMLResponse)
async def home():return Path("frontend/index.html").read_text(encoding="utf-8")
