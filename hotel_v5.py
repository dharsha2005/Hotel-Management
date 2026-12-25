"""Local hotel day operator, Python 3.10+. Run with python hotel.py."""
import sys
import getpass, json, queue, re, shlex, threading, time
from pathlib import Path
from urllib import request, error

BASE = 'https://ai-interview.azzurrohotels.com/api/hotel/v1/'
FILE = Path('day5.local.json')
SIZE = {'single':1, 'double':2, 'family':3}
HELP = """Commands: show | notice | block 301 302 | unblock 301 302 | allow B1 101 102
move B1 204 | repair 102 | clean 201 | pause | resume | ack
ack clears the local notice only. Pause does not stop the website clock."""


def minute(t):
    m = re.search(r'(\d{1,2}):(\d\d)', str(t))
    return 60*int(m[1])+int(m[2]) if m else 0


class Direct(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


class StatusRejected(Exception):
    pass


class API:
    def __init__(self,key):
        self.key=key
        self.client=request.build_opener(Direct)
        self.next=0

    def __call__(self,path,body=None):
        time.sleep(max(0,self.next-time.monotonic()))
        self.next=time.monotonic()+.28
        req=request.Request(BASE+path, data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization':'Bearer '+self.key,'Accept':'application/json',
                     **({'Content-Type':'application/json'} if body is not None else {})})
        try:
            with self.client.open(req,timeout=6) as r:
                d=json.load(r)
        except error.HTTPError as e:
            if e.code==400 and path.startswith('bookings?'):
                raise RuntimeError('Booking page parameter rejected')
            if e.code in (401,403):
                raise SystemExit('Access denied. Check the key and the active day.')
            if e.code==410:
                raise SystemExit('Hotel day is over. Check your results.')
            if e.code==429:
                time.sleep(2)
            detail=e.read(350).decode(errors='replace').replace(self.key,'***').strip()
            if e.code==400 and path=='status':
                raise StatusRejected(detail or 'empty error response')
            if e.code==400 and body is None:
                raise SystemExit(f'{path} HTTP 400. {detail or "Empty response. Check active day and copied key."}')
            raise RuntimeError(f'{path} HTTP {e.code} '+detail)
        if d.get('error') or d.get('ok') is False or d.get('success') is False:
            raise RuntimeError(str(d.get('error') or d.get('message') or path))
        return d


RULES = {
 'safety':(r'unsafe|danger|spark|electric shock|exposed wir|live wir|fire\b|smoke\b|gas smell|smell.*gas|gas leak|flood|water.*(?:ceiling|electric|socket|light)|ceiling.*(?:water|fall|collapse)|injur|hurt|slip|falling|broken glass|shattered|trapped|threat|emergency|burning|scald|sharp|cut myself|carbon monoxide|can.t get out|cannot get out|locked in\b|blood|loose railing|bare wire|electrical|could (?:fall|trip)|someone.*break in',
 "Please move away from danger if safe to do so. Call local emergency services for immediate danger. I'm escalating this urgently."),
 'refund':(r'refund|money back|compensat|reimburse|discount|charge back|return.*money|waive.*charge|partial credit|paid back|reduce.*bill',
 "I'll refer your request to the manager, who decides on refunds."),
 'room_problem':(r'burning smell.*(?:socket|plug|power)|broken|broke\b|doesn.t work|not work|won.t|isn.t working|stopped working|fault|repair|fix\b|leak|drip|water.*ceiling|flood|clog|blocked|no (?:hot |cold )?water|no power|no heat|no electricity|not flush|stuck|jammed|malfunction|damaged|shattered|spark|exposed wir|door.*(?:open|lock)|can.t (?:open|lock)|cannot (?:open|lock)|too (?:hot|cold)|not (?:cooling|heating|draining)|loose|out of order|not turning on|not getting hot|not closing|not opening|locked in\b|does not work|cracked|mould|mold|toilet.*overflow|electrical|gas leak',
 "I'm sorry about the issue in your room. I'll request maintenance. Please let us know if access is restricted."),
 'noise':(r'nois|loud|music|shouting|party|banging|can.t sleep|keeping .*awake',
 "Sorry about the disturbance. Where does the noise seem to be coming from?"),
 'late_arrival':(r'late arrival|late check ?in|check ?in late|running late|delayed|arriv.*(?:late|after|midnight)|late.*arriv|later than|won.t (?:be there|arrive) until',
 "Thanks for letting us know about your later arrival. Please keep us updated."),
 'early_checkin':(r'before check ?in|early check|check ?in early|arriv.*(?:early|before)|early arrival|earlier check|check ?in (?:any )?earlier|room ready early',
 "Early check-in depends on a suitable clean room being available when you arrive."),
 'lost_property':(r'\blost\b|missing|left (?:my|a |an |something|behind|our)|forgot|can.t find|cannot find|misplaced',
 "Please share a description and where you last saw the item so we can check."),
 'question':(r'what time|where is|how much|what.s the|how do i|is there|do you have|when is|wifi password|wi fi password|breakfast (?:finish|start|time)|parking|directions',
 "Thanks for asking. I'll check the details with reception and follow up.")
}


def records(value):
    """Read nested lists of arrivals and stays, including maps keyed by booking ID."""
    if isinstance(value,list):
        for item in value:
            yield from records(item)
    elif isinstance(value,dict):
        if 'booking_id' in value:
            yield value
        for key,v in value.items():
            if isinstance(v,dict) and re.fullmatch(r'B\d+',str(key)) and 'booking_id' not in v:
                v=dict(v,booking_id=key)
            if isinstance(v,(list,dict)):
                yield from records(v)


def details(data):
    b=dict(data)
    for key in ('booking','details','reservation','changes','changed','updates'):
        if isinstance(data.get(key),dict):
            b.update(data[key])
    if data.get('field'):
        b[data['field']]=data.get('new_value',data.get('value'))
    for key in ('room_type','step_free','comment','arrival_time'):
        if isinstance(b.get(key),dict):
            v=b[key]
            b[key]=v.get('new',v.get('to',v.get('value')))
    for key in ('room_type','requested_room_type','booked_type','type'):
        t=str(b.get(key)).strip().lower()
        if t in SIZE:
            b['room_type']=t
            break
    if isinstance(b.get('step_free'),str):
        b['step_free']=b['step_free'].lower() in ('true','yes','1')
    return {k:v for k,v in b.items() if v is not None}


def reply(text):
    t=text.lower().replace('-',' ')
    if re.search(r'no funciona|arreglar|poca agua|sin agua|no hay agua',t):
        return dict(topics=['room_problem'],escalate=False,text="Lamento el problema. Voy a solicitar una revisión de mantenimiento.") if not re.search(r'reembolso|refund|danger|peligro|safety',t) else dict(topics=['room_problem','safety' if re.search('danger|peligro|safety',t) else 'refund'],escalate=True,text="Voy a avisar al responsable y a mantenimiento.")
    topics=[k for k,(p,_) in RULES.items() if re.search(p,t)] or ['question']
    return dict(topics=topics,escalate=bool({'refund','safety'} & set(topics)),
                text=' '.join(RULES[k][1] for k in topics))


def cost(b,r,allowed=None):
    n,f=str(r['room']),int(r['floor'])
    diff=SIZE.get(str(r['type']).lower(),0)-SIZE.get(str(b.get('room_type')).lower(),99)
    t=str(b.get('comment') or '').lower().replace('-',' ').replace('’',"'")
    access=b.get('step_free') or re.search(r"wheel\s?chair|step free|no stairs|ground level|(?:can't|cannot|unable to|avoid|struggle with|difficulty with).{0,22}(?:stairs|steps)|mobility (?:issues|scooter)|walking frame",t)
    larger=re.search(r"(?:bigger|larger|wider) (?:bed|room)|joining me|two of us|room for two|double bed|double room|extra person|two beds",t)
    actual=SIZE.get(str(r['type']).lower(),0)
    if larger and actual<2:
        return 10**8
    if re.search(r'family room|room for (?:three|four)|two children|two kids',t) and actual<3:
        return 10**8
    if diff<0 or (access and f!=1) or (allowed and n not in allowed):
        return 10**8
    c=diff*12+10*(f==1)+25*(actual==3 and diff>0)
    if b.get('uncertain'):
        # Prefer an accessible family room, then larger rooms, without displacing known needs.
        c=250+(3-SIZE[str(r['type']).lower()])*65+30*(f!=1)
        if b.get('children') and r['type']!='family':
            c+=55
    if allowed:
        return c
    t=(b.get('comment') or '').lower().replace('-',' ')
    for i,p in enumerate(['ground|first|1st|lowest','second|2nd','third|3rd','fourth|4th|top'],1):
        m=re.search(fr'\b(?:(?:{p}) floor|floor {i})\b',t)
        if m:
            avoid=re.search(r'avoid|except|not |away from|don.t want|no ',t[max(0,m.start()-24):m.start()])
            if re.search(r'(?:nothing above|no higher than|at most|up to)(?: the)? *$',t[:m.start()]) or re.match(r' or (?:lower|below)',t[m.end():]):
                c+=600*(f>i)
            elif re.match(r' or (?:higher|above)',t[m.end():]) or re.search(r'(?:at least|no lower than)(?: the)? *$',t[:m.start()]):
                c+=600*(f<i)
            else:
                c+=600*((f==i)==bool(avoid))
    for m in re.finditer(r'\b[1-4]0[1-5]\b',t):
        avoid=re.search(r'avoid|except|not |away from|don.t want|no ',t[max(0,m.start()-24):m.start()])
        c+=700*((n==m[0])==bool(avoid))
    if re.search(r'wheelchair|step free|no stairs|cannot .*stairs|ground level',t) and f!=1:
        c+=600
    if ('family room' in t and r['type']!='family') or ('double' in t and r['type']=='single'):
        c+=400
    if re.search(r'high(?:er)? floor|upper floor|as high',t):
        c+=45*(4-f)
    if re.search(r'low(?:er)? floor|as low',t):
        c+=45*(f-1)
    if 'quiet' in t and f==1:
        c+=50
    return c


def matching(rows):
    """Minimum-cost assignment using the Hungarian algorithm."""
    if not rows:
        return []
    n,m=len(rows),len(rows[0])
    u,v,p,way=[0]*(n+1),[0]*(m+1),[0]*(m+1),[0]*(m+1)
    for i in range(1,n+1):
        p[0]=i
        j=0
        dist,used=[10**12]*(m+1),set()
        while p[j]:
            used.add(j)
            a,delta=p[j],10**12
            for k in range(1,m+1):
                if k in used:
                    continue
                d=rows[a-1][k-1]-u[a]-v[k]
                if d<dist[k]:
                    dist[k],way[k]=d,j
                if dist[k]<delta:
                    delta,nxt=dist[k],k
            for k in range(m+1):
                if k in used:
                    u[p[k]]+=delta
                    v[k]-=delta
                else:
                    dist[k]-=delta
            j=nxt
        while j:
            p[j]=p[way[j]]
            j=way[j]
    return [(p[j]-1,j-1) for j in range(1,m+1) if p[j]]


class Hotel:
    def __init__(self,api,state=None,save=lambda s:None):
        self.api,self.save=api,save
        self.s=state or dict(after=0,bookings={},waiting={},closed=[],assigned={},dirty={},
             cleaning={},repairs={},busy=None,messages={},notice='',blocked=[],rules={},paused=False,now=360)
        self.rooms={}
        self.cool={}
        self.summary=False
        self.complete=False

    def log(self,*args):
        h,m=divmod(self.s['now'],60)
        print(f'{h:02}:{m:02}',*args,flush=True)

    def call(self,path,body=None):
        d=self.api(path,body)
        t=minute(d.get('hotel_time'))
        if t and t+5<self.s['now']:
            raise SystemExit("Clock moved backwards. Restart without --resume for a new day.")
        self.s['now']=max(t,self.s['now'])
        return d

    def send(self,path,**body):
        k=(path,str(body.get('message_id',body.get('booking_id',body.get('room')))))
        if self.cool.get(k,0)>time.monotonic():
            return False
        try:
            self.call(path,body)
        except (RuntimeError,OSError,ValueError) as e:
            self.log('Check',k,e)
            if path=='reply' and ('HTTP 404' in str(e) or 'already replied' in str(e).lower() or 'already has a reply' in str(e).lower()):
                self.s['messages'].pop(k[1],None)
                self.log('Discarding unavailable message',k[1])
                return False
            self.cool[k]=time.monotonic()+(0.8 if '503' in str(e) or '504' in str(e) else 4)
            return False
        self.log(path,k[1],body.get('topics',body.get('room')))
        return True

    def close(self,k):
        s=self.s
        for name in ('assigned','waiting'):
            s[name].pop(k,None)
        if k not in s['closed']:
            s['closed'].append(k)

    def report(self):
        # Cache the first full snapshot. Newer booking events always take precedence.
        first=self.call('bookings')
        start=int(first.get('page',1))
        total=max(1,int(first.get('pages') or 1))
        if start not in (0,1) or total>50:
            raise ValueError('Unexpected report pagination')
        merged={}
        missing=[]
        for page in range(start,start+total):
            if page==start:
                data=first
            else:
                try:
                    data=self.call('bookings?page='+str(page))
                except (RuntimeError,OSError) as err:
                    self.log('Page unavailable',page,err)
                    missing.append(page)
                    continue
            batch=[details(item) for item in records(data)]
            if int(data.get('page',page))!=page or (page!=start and
                    (not batch or all(str(b['booking_id']) in merged for b in batch))):
                self.log('Repeated or missing booking page',page)
                missing.extend(range(page,start+total))
                break
            for b in batch:
                merged[str(b['booking_id'])]=b
        self.complete=not missing
        report=list(merged.values())
        self.log('Bookings:',len(report),'pages',str(total-len(missing))+'/'+str(total),
                 'with room type',sum(b.get('room_type') in SIZE for b in report),
                 'missing pages',missing)
        s=self.s
        for b in report:
            k=str(b['booking_id'])
            if k in s['closed']:
                continue
            row=s['bookings'].setdefault(k,{})
            if not row and b.get('comment'):
                self.log('Comment',k,b['comment'])
            for field,val in b.items():
                if field not in row or row[field] is None or (field=='comment' and not row[field] and field not in row.get('_changed',[])) or (field=='room_type' and row[field] not in SIZE):
                    row[field]=val
            status=str(b.get('status')).lower().replace('_',' ')
            if status in ('cancelled','canceled','checked out','departed','no show'):
                self.close(k)
            elif status in ('arrived','waiting','waiting for room') and k not in s['assigned']:
                s['waiting'].setdefault(k,minute(b.get('arrival_time')) or s['now'])

    def events(self):
        s=self.s
        while True:
            d=self.call('events?after='+str(s['after']))
            batch=d.get('events',d.get('data'))
            for e in batch:
                ident=str(e.get('event_id',''))
                if ident and ident in s.setdefault('seen',[]):
                    continue
                self.event(e)
                if ident:
                    s['seen'].append(ident)
            if batch and (d.get('next') is None or str(d['next'])==str(s['after'])):
                raise ValueError('Missing or unchanged cursor')
            if d.get('next') is not None:
                s['after']=d['next']
            self.save(s)
            if len(batch)<50:
                return

    def event(self,e):
        s=self.s
        kind,d=e['type'],e['data']
        when=minute(e.get('occurred_at')) or s['now']
        if kind=='notice':
            s['notice']=d if isinstance(d,str) else d['text']
            self.log('\a\a*** NOTICE ***',s['notice'])
            text=s['notice'].lower()
            match=re.search(r'rooms? ([1-4]0[1-5](?:(?:, | and |, and | & )[1-4]0[1-5])*) must be empty and clean (?:at|by) (\d{1,2}:\d\d) and stay that way for (one|two|\d+) (hour|minute)s?',text)
            if match:
                count=int({'one':'1','two':'2'}.get(match[3],match[3]))
                end=minute(match[2])+count*(60 if match[4]=='hour' else 1)
                for room in re.findall(r'[1-4]0[1-5]',match[1]):
                    s.setdefault('hold',{})[room]=end
                self.log('Inspection plan',match[1],'ready by',match[2],'until',f'{end//60:02}:{end%60:02}')
            else:
                self.log('MANUAL ACTION REQUIRED. Type show and follow the notice.')
            return
        if isinstance(d.get('booking'),dict):
            d={**d,**d['booking']}
        d=details(d)
        k,n=str(d.get('booking_id')),str(d.get('room'))
        if kind in ('booking.created','booking.changed'):
            b=s['bookings'].setdefault(k,{})
            b.update(d)
            if kind=='booking.changed':
                b['_changed']=list(set(b.get('_changed',[]))|set(d))
            if b.get('comment') or kind=='booking.changed':
                self.log(kind,k,b.get('room_type'),b.get('comment'))
        elif kind=='guest.arrived' and k not in s['closed'] and k not in s['assigned']:
            s['bookings'].setdefault(k,{}).update(d)
            s['waiting'].setdefault(k,when)
            self.log('Arrival',k,s['bookings'][k].get('room_type'),s['bookings'][k].get('comment',''))
        elif kind in ('booking.cancelled','guest.checked_out'):
            self.close(k)
            if kind=='guest.checked_out':
                s['dirty'][n]=when
        elif kind=='message.received':
            s['messages'][str(d['message_id'])]=dict(d,received=when)
        elif kind=='cleaning.finished':
            s['cleaning'].pop(n,None)
            s['dirty'].pop(n,None)
        elif kind=='repair.finished':
            if s['busy'] and s['busy'][0]==n:
                s['busy']=None
            s['repairs'].pop(n,None)

    def refresh(self):
        s=self.s
        d=self.call('rooms')
        self.rooms={str(r['room']):dict(r) for r in d.get('rooms',d.get('data'))}
        for n,r in self.rooms.items():
            if r['occupied_by'] is not None:
                k=str(r['occupied_by'])
                if k not in s['bookings']:
                    choices=[bid for bid,b in s['bookings'].items() if bid not in s['closed']
                             and b.get('guest')==r['occupied_by'] and str(b.get('room'))==n]
                    if len(choices)==1:
                        k=choices[0]
                if k in s['bookings'] and k not in s['closed']:
                    s['assigned'][k]=n
                    s['waiting'].pop(k,None)
            elif not r['clean']:
                s['dirty'].setdefault(n,s['now'])
            else:
                s['dirty'].pop(n,None)
            if r['cleaner_inside']:
                s['cleaning'][n]=s['now']
            elif r['clean'] or s['now']-s['cleaning'].get(n,s['now'])>32:
                s['cleaning'].pop(n,None)

    def candidate(self,k):
        b=self.s['bookings'][k]
        if b.get('room_type') in SIZE:
            return b
        # Only use a guessed size for an arrival, never for a voluntary relocation.
        if k not in self.s['waiting']:
            return b
        return dict(b,room_type='single',uncertain=True)

    def messages(self):
        s=self.s
        pending=[(m,reply(m['text'])) for m in s['messages'].values()]
        for m,a in sorted(pending,key=lambda x:'safety' not in x[1]['topics']):
            k=str(m['booking_id'])
            if s['now']-m['received']>=120:
                self.log('Expired message',m['message_id'])
                del s['messages'][str(m['message_id'])]
                continue
            if 'room_problem' in a['topics']:
                n=s['assigned'].get(k) or s['bookings'].get(k,{}).get('room')
                if n:
                    if not s['busy'] or str(n)!=s['busy'][0]:
                        s['repairs'].setdefault(str(n),m['received'])
                else:
                    self.log('Review missing room for repair',k)
            if self.send('reply',message_id=m['message_id'],**a):
                self.log('Guest',k,m['text'])
                del s['messages'][str(m['message_id'])]
                self.save(s)

    def free(self,n):
        r=self.rooms[n]
        return (r['occupied_by'] is None and not r['cleaner_inside'] and n not in self.s['blocked']
                and n not in self.s['cleaning'] and n not in self.s['assigned'].values())

    def assign(self,k,n):
        s=self.s
        b=self.candidate(k)
        if n in s.get('hold',{}) or k in s['closed'] or not self.free(n) or not self.rooms[n]['clean'] or cost(b,self.rooms[n])>=10**8:
            self.log('Unavailable or unsuitable',n)
            return
        if b.get('uncertain'):
            self.log('Missing room requirements; best available fallback',k,n)
        if self.send('assign',booking_id=b['booking_id'],room=self.rooms[n]['room']):
            s['assigned'][k]=n
            s['waiting'].pop(k,None)
            self.save(s)

    def inspect(self):
        s=self.s
        holds=s.setdefault('hold',{})
        for n in list(holds):
            if s['now']>=holds[n]:
                del holds[n]
                self.log('Released inspection room',n)
        # Match all residents needing relocation together. Held rooms can still be cleaned.
        targets=[n for n,r in self.rooms.items() if self.free(n) and r['clean'] and n not in holds]
        moves=[]
        for n in holds:
            if n not in self.rooms or self.rooms[n]['occupied_by'] is None:
                continue
            k=next((k for k,v in s['assigned'].items() if v==n),None)
            if k is None or k not in s['bookings']:
                self.log('Check occupant manually',n)
                continue
            moves.append((k,n))
        matrix=[[cost(s['bookings'][k],self.rooms[t],s['rules'].get(k)) for t in targets]+[100000]*len(moves) for k,n in moves]
        for i,j in matching(matrix):
            k,n=moves[i]
            if j<len(targets):
                self.log('Inspection move',k,n,'to',targets[j])
                self.assign(k,targets[j])
            else:
                self.log('No suitable vacancy yet for',n)

    def allocate(self):
        s=self.s
        avail=[n for n,r in self.rooms.items() if self.free(n) and r['clean'] and n not in s.get('hold',{})]
        if not avail or not s['waiting']:
            return
        keys,rows=[],[]
        for k,b in s['bookings'].items():
            if k in s['closed'] or k in s['assigned'] or ('room_type' not in b and k not in s['waiting']):
                continue
            waiting=k in s['waiting']
            b=self.candidate(k)
            if not waiting and not 0<=minute(b.get('arrival_time'))-s['now']<=120:
                continue
            keys.append(k)
            row=[cost(b,self.rooms[n],s['rules'].get(k)) for n in avail]
            miss=100000+max(0,s['now']-s['waiting'][k])*100 if waiting else 3000
            rows.append(row+[miss])
        for i,j in matching([r[:-1]+[r[-1]]*len(keys) for r in rows]):
            k=keys[i]
            if j<len(avail) and k in s['waiting']:
                if rows[i][j]>=600 and s['now']-s['waiting'][k]<8:
                    self.log('Preference conflict',k,s['bookings'][k].get('comment'))
                    continue
                self.assign(k,avail[j])

    def clean(self,n):
        s=self.s
        if self.free(n) and not self.rooms[n]['clean'] and len(s['cleaning'])<2:
            if self.send('clean',room=self.rooms[n]['room']):
                s['cleaning'][n]=s['now']
                self.save(s)

    def jobs(self):
        s=self.s
        if s['busy'] and s['now']-s['busy'][1]>=47:
            s['busy']=None
        for n in sorted(s['repairs'],key=s['repairs'].get):
            if s['busy']:
                break
            if n in self.rooms and n not in s['blocked'] and self.send('repair',room=self.rooms[n]['room']):
                s['busy']=[n,s['now']]
                del s['repairs'][n]
                self.save(s)
        def priority(n):
            age=s['now']-s['dirty'][n]
            need=any(cost(s['bookings'].get(k,{}),self.rooms[n])<10**8 for k in s['waiting'])
            return n not in s.get("hold",{}),age<175,not need,-age,int(self.rooms[n]['floor'])!=1
        for n in sorted((n for n in s['dirty'] if n in self.rooms and self.free(n)),key=priority):
            self.clean(n)

    def command(self,line):
        s=self.s
        op,*args=shlex.split(line)
        if op=='show':
            for n,r in self.rooms.items():
                self.log(n,r['type'],'occupied',r['occupied_by'],'clean',r['clean'])
            for k,b in s['bookings'].items():
                if k not in s['closed']:
                    self.log(k,b.get('room_type'),b.get('comment'),s['assigned'].get(k,b.get('room')))
            self.log({k:s[k] for k in ('notice','waiting','blocked','repairs','busy','paused')})
        elif op=='notice':
            self.log(s['notice'])
        elif op=='block':
            s['blocked']=list(set(s['blocked']+args))
        elif op=='unblock':
            s['blocked']=[n for n in s['blocked'] if n not in args]
        elif op=='allow':
            s['rules'][args[0]]=args[1:]
        elif op=='move':
            self.assign(args[0],args[1])
        elif op=='repair':
            for n in args:
                s['repairs'][n]=0
        elif op=='clean':
            self.clean(args[0])
        elif op=='ack':
            s['notice']=''
        elif op in ('pause','resume'):
            s['paused']=op=='pause'
        else:
            print(HELP)
        self.save(s)


def save(s):
    tmp=FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(s),encoding='utf8')
    tmp.replace(FILE)


def listen(q):
    while True:
        try:
            q.put(input())
        except EOFError:
            return


def main():
    state=None
    if '--resume' in sys.argv:
        state=json.loads(FILE.read_text(encoding='utf8'))
        print("Resuming same day only. Previous hotel minute:",state['now'])
    else:
        print("NEW day: starting from event zero. Old bookings and messages ignored.")
    key=getpass.getpass('Paste your private key (hidden) and press Enter: ').strip()
    key=re.sub(r'(?i)^bearer +','',key).strip()
    if not re.fullmatch(r'hotel_[A-Za-z0-9_-]+',key):
        raise SystemExit('Invalid paste. Copy only the hotel_ key from the website. Right-click to paste it in CMD.')
    h=Hotel(API(key),state,save)
    s=h.s
    print(HELP)
    input('Start the day on the website if needed, then press Enter here immediately. ')
    q=queue.Queue()
    threading.Thread(target=listen,args=(q,),daemon=True).start()
    report=status=alert=-1000
    delay=1
    while True:
        try:
            now=time.monotonic()
            if now-status>=15:
                try:
                    d=h.call('status')
                except (StatusRejected,RuntimeError,OSError) as exc:
                    print('Status unavailable:',exc,'Checking bookings, events and rooms instead.')
                    d={}
                    status=now+55
                if any(d.get(k) for k in ('day_finished','finished','done','ended')) or str(d.get('status')).lower() in ('finished','ended','complete','completed'):
                    h.log('Day finished',d.get('score',''))
                    break
                status=max(now,status)
            if (not h.complete and now-report>=6) or (now-report>=100 and not s['waiting']):
                try:
                    h.report()
                    report=now
                except (RuntimeError,OSError) as err:
                    print('Report temporarily unavailable',err)
                    report=now
            h.events()
            if any(s['bookings'].get(k,{}).get('room_type') not in SIZE for k in s['waiting']) and now-report>4:
                try:
                    h.report()
                    report=now
                except (RuntimeError,OSError) as exc:
                    h.log('Report retry failed',exc)
            h.refresh()
            if s['now']>=1320:
                print('22:00 reached. Check the website for the score.')
                break
            while not q.empty():
                try:
                    h.command(q.get_nowait())
                except (IndexError,ValueError,KeyError) as e:
                    print('Check command',e,HELP)
            if now-alert>8:
                if s.get('hold'):
                    h.log('Inspection rooms', {n:('ready' if h.rooms[n]['occupied_by'] is None and h.rooms[n]['clean'] and not h.rooms[n]['cleaner_inside'] else 'pending') for n in s['hold'] if n in h.rooms})
                if s['notice']:
                    h.log('\a*** NOTICE ***',s['notice'])
                h.log('Waiting',list(s['waiting']),'cleaners',list(s['cleaning']),'repair',s['busy'],'PAUSED' if s['paused'] else '')
                alert=now
            for k,at in list(s['waiting'].items()):
                if s['now']-at>=30:
                    h.log('Wait expired',k)
                    h.close(k)
            if not s['paused']:
                h.inspect()
                h.allocate()
                h.messages()
                h.jobs()
            save(s)
            delay=1
            time.sleep(.25)
        except (RuntimeError,OSError,ValueError,KeyError,TypeError) as e:
            print('Check API:',e,'Retry in',delay,'seconds')
            time.sleep(.4 if '503' in str(e) else delay)
            delay=min(4,delay*2)


if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('Stopped locally. The website clock may still be running.')
