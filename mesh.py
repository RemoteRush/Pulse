"""Opt-in Pulse peer groups. Each connection exchanges two local snapshots.

Only a paired peer's own measurements are accepted. Peer introductions contain
addresses, not other people's readings. No controller or network commands.
"""
from collections import deque
import base64
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import platform
import re
import secrets
import socket
import struct
import threading
import time

import psutil
from cryptography.fernet import Fernet, InvalidToken
import profile_store

PORT = 47821
LIMIT = 32
TIMEOUT = 3
LIVE = 12
NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10', '127.0.0.0/8'))


def address(value):
    if not isinstance(value,str):
        raise ValueError('Expected a private IPv4 address.')
    ip = ipaddress.IPv4Address(value)
    if not any(ip in net for net in NETWORKS):
        raise ValueError('Choose a private LAN or VPN IPv4 address.')
    return str(ip)


def endpoint(local,remote):
    """Keep loopback test groups isolated from LAN and VPN groups."""
    ip = address(remote)
    if local==ip or local.startswith('127.')!=ip.startswith('127.'):
        raise ValueError('Enter an address on another machine on the same private network.')
    return ip


def interfaces():
    addresses = []
    stats = psutil.net_if_stats()
    for name, items in psutil.net_if_addrs().items():
        if name in stats and not stats[name].isup:
            continue
        for item in items:
            if item.family == socket.AF_INET:
                try:
                    ip = address(item.address)
                except ValueError:
                    continue
                if not ip.startswith('127.'):
                    addresses.append((ip, name))
    return sorted(addresses, key=lambda a: any(t in a[1].lower()
                  for t in ('virtual','vethernet','vmware','docker','bridge')))


def clean(value, limit=48):
    if not isinstance(value, str):
        raise ValueError('Expected text.')
    result = ''.join(c for c in value if c.isprintable()).strip()[:limit]
    if not result:
        raise ValueError('Enter a machine name.')
    return result


def machine(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{24}',value):
        raise ValueError('Invalid peer identity.')
    return value


def number(value, high=100, optional=True):
    if value is None and optional:
        return None
    if type(value) not in (int,float) or not 0 <= value <= high or not math.isfinite(value):
        raise ValueError('Invalid metric.')
    return value


def checked_list(items, maximum):
    if not isinstance(items, list) or len(items)>maximum:
        raise ValueError('Invalid list.')
    return items


def docker_states(report):
    """Keep only the fields needed to detect transitions from a direct peer."""
    if not isinstance(report,dict) or report.get('Available') is not True:
        return None
    age, rows = report.get('Age',0), report.get('Rows')
    if type(age) is not int or not 0<=age<20 or not isinstance(rows,list) or len(rows)>80:
        return None
    states = {}
    for row in rows:
        if not isinstance(row,dict):
            return None
        for key,limit in (('Id',12),('Name',96),('State',20),('Status',96)):
            value = row.get(key)
            if not isinstance(value,str) or not value or len(value)>limit or not value.isprintable():
                return None
        if row['Id'] in states:
            return None
        states[row['Id']] = (row['Name'],row['State'],row['State']=='running' and '(unhealthy)' in row['Status'])
    return states


def snapshot(data):
    """Whitelist the metrics schema on both ends. Rebuild IDs for local use."""
    def device(d, key):
        return dict(name=clean(d['name'],110),id=key,load=number(d['load']),
                    temp=number(d['temp'],160))
    if data is None:
        return None
    ram = data['ram']
    memory = dict(id='ram',load=number(ram['load'],100,False),
                  total=number(ram['total'],2**62,False),used=number(ram['used'],2**62,False))
    gpus = [device(d,'gpu'+str(i)) for i,d in enumerate(checked_list(data['gpus'],16))]
    drives = []
    count = 0
    for i,d in enumerate(checked_list(data['drives'],48)):
        entry = device(d,'drive'+str(i))
        volumes = checked_list(d['volumes'],48)
        count += max(1,len(volumes))
        if count>64:
            raise ValueError('Too many storage volumes.')
        entry.update(read=number(d['read'],2**60),write=number(d['write'],2**60),
            volumes=[dict(label=clean(v['label'],80),used=number(v['used'],2**80,False),
                          total=number(v['total'],2**80,False),
                          percent=number(v['percent'],100,False)) for v in volumes])
        drives.append(entry)
    return dict(cpu=device(data['cpu'],'cpu'),gpus=gpus,ram=memory,drives=drives)


def code_key(code):
    raw = base64.b32decode(code + '='*((-len(code))%8))
    if len(raw)!=16 or base64.b32encode(raw).decode().rstrip('=')!=code:
        raise ValueError('Check the invitation code.')
    return base64.urlsafe_b64encode(hashlib.sha256(b'Pulse invite v1'+raw).digest())


def parse_invite(text):
    if not isinstance(text,str) or len(text)>256:
        raise ValueError('Paste just the private address and invitation code.')
    parts = text.strip().upper().split(maxsplit=1)
    if len(parts)!=2:
        raise ValueError('Paste the address and code from Invite machine.')
    code = re.sub(r'[\s-]', '',parts[1])
    if not re.fullmatch('[A-Z2-7]{26}',code):
        raise ValueError('The code should contain 26 letters and digits.')
    return address(parts[0]), code_key(code)


def receive(sock,n,deadline):
    if n>131072:
        raise ValueError('Packet too large.')
    buf = bytearray()
    while len(buf)<n:
        left = deadline-time.monotonic()
        if left<=0:
            raise TimeoutError
        sock.settimeout(left)
        chunk = sock.recv(n-len(buf))
        if not chunk:
            raise EOFError
        buf.extend(chunk)
    return bytes(buf)


def send(sock,box,context,obj):
    payload = json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    token = box.encrypt(context + payload)
    if len(token)>131072:
        raise ValueError('Packet too large.')
    sock.sendall(struct.pack('!I',len(token))+token)


def read(sock,box,context,end):
    size, = struct.unpack('!I',receive(sock,4,end))
    content = box.decrypt(receive(sock,size,end))
    if not content.startswith(context):
        raise InvalidToken
    result = json.loads(content[len(context):])
    if not isinstance(result,dict):
        raise ValueError('Expected a message.')
    return result


# The peers prove possession of the key with fresh, direction-specific
# challenges. No reliance on wall clocks, which can differ between machines.
def exchange(local,remote,kind,box,packet,port,connection=None):
    with connection or socket.socket(socket.AF_INET,socket.SOCK_STREAM) as sock:
        end = time.monotonic()+TIMEOUT
        sock.settimeout(TIMEOUT)
        sock.bind((address(local),0))
        sock.connect((endpoint(local,remote),port))
        nonce = secrets.token_bytes(24)
        sock.sendall(b'PLS1'+kind+nonce)
        proof = read(sock,box,b'server'+nonce,end)
        challenge = bytes.fromhex(proof['challenge'])
        if len(challenge)!=24:
            raise InvalidToken
        send(sock,box,b'client'+nonce+challenge,packet)
        return read(sock,box,b'result'+nonce+challenge,end)


ERRORS = (ValueError,TypeError,KeyError,OSError,EOFError,InvalidToken,OverflowError,
          RecursionError,AttributeError,IndexError)


def listener(host,port):
    sock = socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    try:
        if os.name=='nt':
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        else:
            sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind((address(host),port))
        sock.listen(32)
        sock.settimeout(.5)
        return sock
    except Exception:
        sock.close()
        raise


class Mesh:
    def __init__(self, path, port=PORT):
        self.path = Path(path)
        self.port = port
        self.lock = threading.RLock()
        self.state = None
        self.sock = self.invitation = None
        self.current = None
        self.docker = None
        self.alerts = deque(maxlen=50)
        self.docker_baselines = {}
        self.events = {}
        self.retired = {}
        self.error = ''
        self.inbound = {}
        self.dialing = set()
        self.outgoing = threading.BoundedSemaphore(8)
        self.closed = False
        self.profile_error = False
        try:
            state,migrate = profile_store.load_group(self.path)
            me = self._identity(state)
            Fernet(state['key'].encode())
            others = state['peers']
            if (not isinstance(others,dict) or len(others)>=LIMIT
                    or type(state['enabled']) is not bool):
                raise ValueError
            peers = self._members(me,list(others.values()))
            if any(key!=p['id'] for key,p in others.items()):
                raise ValueError
            validated = dict(me,key=state['key'],peers=peers,enabled=state['enabled'])
            if 'share_docker' in state:
                validated['share_docker'] = state['share_docker'] is True
            if migrate:
                self._commit(validated)
            else:
                self.state = validated
            if self.state['enabled']:
                self.reconnect()
        except FileNotFoundError:
            pass
        except ERRORS:
            self.profile_error = True
            self.error = 'Could not read group.json. Sharing is off. Check your account and file permissions.'

    @property
    def active(self):
        return self.sock is not None

    def _identity(self,peer):
        return dict(id=machine(peer['id']),name=clean(peer['name'],32),
                    host=address(peer['host']),os=clean(peer['os'],20))

    def _members(self,me,items):
        peers = {}
        hosts = set()
        for item in checked_list(items,LIMIT-1):
            peer = self._identity(item)
            host = endpoint(me['host'],peer['host'])
            if host in hosts or peer['id']==me['id'] or peer['id'] in peers:
                raise ValueError('Conflicting group members.')
            hosts.add(host)
            peers[peer['id']] = peer
        return peers

    def _self(self):
        s = self.state
        return dict(id=s['id'],name=s['name'],host=s['host'],os=platform.system())

    def _commit(self,state):
        profile_store.save_group(self.path,state)
        self.state = state

    def _begin(self,sock):
        self.error = ''
        self.sock = sock
        threading.Thread(target=self._serve,args=(sock,),daemon=True).start()

    def enable(self,host=None):
        with self.lock:
            if self.active or self.closed or not self.state:
                return
            host = address(host or self.state['host'])
            for peer in self.state['peers'].values():
                endpoint(host,peer['host'])
            sock = listener(host,self.port)
            try:
                self._commit(dict(self.state,host=host,enabled=True))
                self._begin(sock)
            except Exception:
                sock.close()
                raise

    def reconnect(self):
        # Login can precede Wi-Fi or VPN availability. Only retry the address
        # selected by the user, never switch to a different network automatically.
        with self.lock:
            if self.closed or self.active or not self.state or not self.state.get('enabled'):
                return
            try:
                self._begin(listener(self.state['host'],self.port))
            except OSError as exc:
                self.error = str(exc)

    def connect(self,name,host,invite=None):
        """Create a group or join any existing member with a single-use invite."""
        host = address(host)
        me = dict(name=clean(name,32),id=secrets.token_hex(12),host=host,os=platform.system())
        with self.lock:
            if self.profile_error:
                raise ValueError(self.error)
            if self.state or self.closed:
                raise ValueError('Leave the current group first.')
        sock = listener(host,self.port)
        try:
            peers = {}
            if invite is None:
                key = Fernet.generate_key().decode()
            else:
                target,secret = parse_invite(invite)
                endpoint(host,target)
                msg = exchange(host,target,b'J',Fernet(secret),me,self.port)
                key = msg['key']
                Fernet(key.encode())
                peers = self._members(me,msg['members'])
                if not any(p['host']==target for p in peers.values()):
                    raise ValueError('The invitation does not match this group.')
            with self.lock:
                if self.closed or self.state:
                    raise ValueError('Connection cancelled.')
                self._commit(dict(me,key=key,peers=peers,enabled=True))
                self._begin(sock)
        except Exception:
            sock.close()
            raise

    def invite(self):
        with self.lock:
            if not self.active or len(self.state['peers'])>=LIMIT-1:
                raise ValueError('Start sharing or remove an inactive machine first.')
            code = base64.b32encode(secrets.token_bytes(16)).decode().rstrip('=')
            self.invitation = (time.monotonic()+600, Fernet(code_key(code)))
            return self.state['host']+' '+code[:6]+'-'+'-'.join(code[i:i+5] for i in range(6,26,5))

    def cancel_invite(self):
        with self.lock:
            self.invitation = None

    def _stop(self):
        self.docker = None
        self.docker_baselines.clear()
        self.alerts.clear()
        self.invitation = None
        sock,self.sock = self.sock,None
        # Pause and Leave also interrupt exchanges that already passed accept().
        for channel in (*self.inbound,*self.dialing,sock):
            if channel is None:
                continue
            # On Linux another thread blocked in accept() can retain a
            # reference to the listener after close. Wake it before rebinding.
            try:
                channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            channel.close()
        self.inbound.clear()
        self.dialing.clear()
        self.events.clear()
        self.retired.clear()

    def disable(self):
        with self.lock:
            self._commit(dict(self.state,enabled=False))
            self._stop()

    def leave(self):
        with self.lock:
            self.path.unlink(missing_ok=True)
            self._stop()
            self.state = None
            self.error = ''

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()

    def rename(self,name):
        with self.lock:
            self._commit(dict(self.state,name=clean(name,32)))

    def forget(self,uid):
        with self.lock:
            if uid in self.events and time.monotonic()-self.events[uid]['seen']<LIVE:
                raise ValueError('This machine is online again.')
            peers = dict(self.state['peers'])
            peers.pop(uid,None)
            self._commit(dict(self.state,peers=peers))
            self.events.pop(uid,None)
            self.docker_baselines.pop(uid,None)

    def publish(self,data,interval,paused=False):
        with self.lock:
            self.current = (data,interval,paused,time.monotonic())
            if paused:
                self.docker = None
                if self.state:
                    self.docker_baselines.pop(self.state['id'],None)

    def share_docker(self, enabled):
        with self.lock:
            self._commit(dict(self.state, share_docker=enabled is True))
            self.docker = None
            self.docker_baselines.pop(self.state['id'],None)

    def docker_alerts(self, dismiss=False):
        with self.lock:
            if dismiss:
                self.alerts.clear()
            return list(self.alerts)

    def _observe_docker(self, peer, report):
        now = time.monotonic()
        previous = self.docker_baselines.pop(peer['id'],None)
        current = docker_states(report)
        if current is None:
            return
        expiry = now + min(20-report.get('Age',0),20 if peer['id']==self.state['id'] else LIVE)
        self.docker_baselines[peer['id']] = expiry,current
        if previous is None or previous[0]<=now:
            return
        for uid,(name,state,unhealthy) in current.items():
            old = previous[1].get(uid)
            if old is None:
                continue
            if state in ('exited','dead') and old[1] in ('running','paused','restarting'):
                event = 'Stopped'
            elif unhealthy and not old[2]:
                event = 'Unhealthy'
            else:
                continue
            self.alerts.appendleft(f"{time.strftime('%H:%M:%S')}   ·   {peer['name']}   ·   {event}   ·   {name}")

    @property
    def docker_enabled(self):
        with self.lock:
            return self.active and self.state.get('share_docker') is True

    def publish_docker(self, rows, partial=False):
        # Only send display fields. Never include raw CLI output, errors or configuration.
        with self.lock:
            if not self.docker_enabled:
                return
            report = dict(Available=rows is not None, Partial=bool(partial),
                          Total=len(rows) if rows else 0, Rows=[])
            for row in (rows or [])[:80]:
                try:
                    cpu, memory, network, disk = row.usage
                    report['Rows'].append(dict(Id=clean(row.id,12), Name=clean(row.name,96),
                        State=clean(row.state,20), Status=clean(row.status,96), Image=clean(row.image,128),
                        Cpu=clean(cpu,20), Memory=clean(memory,48), Network=clean(network,48), Disk=clean(disk,48),
                        Space=clean(row.space,20)))
                except ValueError:
                    report['Partial'] = True
            self.docker = time.monotonic(), report
            self._observe_docker(self.state, report)

    def _packet(self):
        data,interval,paused,stamp = self.current or (None,1,False,0)
        if time.monotonic()-stamp>interval*3+3 and not paused:
            data = None
        if data is not None:
            try:
                data = snapshot(data)
            except ERRORS:
                data = None
        now = time.monotonic()
        packet = dict(peer=self._self(),data=data,interval=interval,paused=paused,
                      members=[p for key,p in self.state['peers'].items()
                               if key in self.events and now-self.events[key]['seen']<LIVE])
        if self.docker and not paused and self.docker_enabled:
            sampled, report = self.docker
            if now-sampled < 20:
                packet['docker'] = dict(report, Age=int(now-sampled))
                # Leave room for encryption and framing inside the existing 128 KiB limit.
                while len(json.dumps(packet,ensure_ascii=False).encode()) > 94000:
                    rows = packet['docker']['Rows']
                    if not rows:
                        del packet['docker']
                        break
                    packet['docker']['Rows'] = rows[:len(rows)//2]
        return packet

    def _learn(self,peer):
        endpoint(self.state['host'],peer['host'])
        if peer['id']==self.state['id']:
            raise ValueError
        peers = self.state['peers']
        if peers.get(peer['id'])!=peer:
            # One endpoint can have only one listener. Rejoining on the same
            # address replaces the retired identity instead of creating a ghost.
            new = {k:v for k,v in peers.items() if v['host']!=peer['host']}
            if len(new)>=LIMIT-1 and peer['id'] not in new:
                raise ValueError('Group full.')
            new[peer['id']] = peer
            self._commit(dict(self.state,peers=new))
            # A previous exchange can finish after a computer has left and
            # rejoined. Remember the exact displaced identities for one live
            # interval so late readings and introductions cannot undo the join.
            now = time.monotonic()
            self.retired = {key:end for key,end in self.retired.items() if now<end}
            for uid,old in peers.items():
                if uid not in new or old['host']!=new[uid]['host']:
                    self.retired[uid,old['host']] = now+LIVE
                    self.events.pop(uid,None)
                    self.docker_baselines.pop(uid,None)
            # An explicit invitation can still admit a returning machine.
            self.retired.pop((peer['id'],peer['host']),None)

    def _accept(self,msg,ip):
        peer = self._identity(msg['peer'])
        if peer['host']!=ip:
            raise ValueError('Unexpected source address.')
        now = time.monotonic()
        if now<self.retired.get((peer['id'],ip),0):
            return
        data = snapshot(msg['data'])
        interval = msg['interval']
        if type(interval) is not int or interval not in (1,2,5) or type(msg['paused']) is not bool:
            raise ValueError
        others = self._members(peer,msg['members']).values()
        self._learn(peer)
        self._observe_docker(peer, None if msg['paused'] else msg.get('docker'))
        # Introductions are used to establish independent, direct connections.
        peers = dict(self.state['peers'])
        known = {p['host'] for p in peers.values()} | {self.state['host']}
        for p in others:
            if (now>=self.retired.get((p['id'],p['host']),0) and
                    p['id']!=self.state['id'] and p['id'] not in peers and
                    p['host'] not in known and len(peers)<LIMIT-1):
                peers[p['id']] = p
                known.add(p['host'])
        if len(peers)!=len(self.state['peers']):
            self._commit(dict(self.state,peers=peers))
        now = time.monotonic()
        last = self.events.get(peer['id'])
        history = last['history'] if last and now-last['seen']<LIVE else {}
        if data:
            data['time'] = time.time()
            if not msg['paused'] and (not last or now-last['seen']>.6):
                for d in [data['cpu']]+data['gpus']:
                    history.setdefault(d['id'],deque(maxlen=61)).append(d['load'])
        self.events[peer['id']] = dict(data=data,seen=now,history=history,
                                      interval=interval,paused=msg['paused'] is True)

    def overview(self):
        with self.lock:
            result = []
            now = time.monotonic()
            for key,p in (self.state or {}).get('peers',{}).items():
                entry = self.events.get(key,{})
                age = now-entry['seen'] if entry else None
                status = ('Offline' if age is None or age>=LIVE else
                          'Paused' if entry['paused'] else 'Live' if entry['data'] else 'Waiting')
                result.append(dict(p,status=status,age=age,data=entry.get('data'),
                                   interval=entry.get('interval',1),
                                   history={k:list(v) for k,v in entry.get('history',{}).items()}))
            return sorted(result,key=lambda p:p['name'].casefold())

    def _incoming(self,sock,conn,ip):
        try:
            with conn:
                address(ip)
                end = time.monotonic()+TIMEOUT
                header = receive(conn,29,end)
                if header[:5] not in (b'PLS1J',b'PLS1M'):
                    return
                join = header[4:5]==b'J'
                nonce = header[5:]
                with self.lock:
                    if sock is not self.sock:
                        return
                    if join:
                        invite = self.invitation
                        if not invite or time.monotonic()>invite[0]:
                            return
                        box = invite[1]
                    else:
                        box = Fernet(self.state['key'].encode())
                challenge = secrets.token_bytes(24)
                send(conn,box,b'server'+nonce,dict(challenge=challenge.hex()))
                msg = read(conn,box,b'client'+nonce+challenge,end)
                with self.lock:
                    if self.sock is not sock:
                        return
                    if join:
                        if self.invitation is not invite or time.monotonic()>invite[0]:
                            return
                        peer = self._identity(msg)
                        if peer['host']!=ip:
                            return
                        self._learn(peer)
                        self.invitation = None
                        peers = [p for k,p in self.state['peers'].items() if k!=peer['id']]
                        reply = dict(key=self.state['key'],members=[self._self()]+peers)
                    else:
                        self._accept(msg,ip)
                        reply = self._packet()
                send(conn,box,b'result'+nonce+challenge,reply)
        except ERRORS:
            pass
        finally:
            with self.lock:
                self.inbound.pop(conn,None)

    def _dial(self,sock,ip,box,packet):
        conn = None
        try:
            with self.lock:
                if self.sock is not sock:
                    return
                conn = socket.socket(socket.AF_INET,socket.SOCK_STREAM)
                self.dialing.add(conn)
            msg = exchange(packet['peer']['host'],ip,b'M',box,packet,self.port,conn)
            with self.lock:
                if self.sock is sock:
                    self._accept(msg,ip)
        except ERRORS:
            pass
        finally:
            with self.lock:
                self.dialing.discard(conn)
            self.outgoing.release()

    def _serve(self,sock):
        next_call = {}
        recent = deque()
        while self.sock is sock:
            now = time.monotonic()
            jobs = []
            with self.lock:
                if self.sock is not sock:
                    return
                next_call = {ip:deadline for ip,deadline in next_call.items() if deadline>now}
                packet = None
                for key,peer in sorted(self.state['peers'].items(),
                        key=lambda item:next_call.get(item[1]['host'],0)):
                    ip = peer['host']
                    if ip==self.state['host'] or now<next_call.get(ip,0):
                        continue
                    seen = self.events.get(key,{}).get('seen',0)
                    # One bidirectional exchange per pair. If the normal dialer
                    # is blocked by a firewall, the other side can initiate.
                    if self.state['id']>key and now-seen<5:
                        continue
                    if self.outgoing.acquire(False):
                        next_call[ip] = now+(2 if now-seen<LIVE else 4)
                        if packet is None:
                            packet = self._packet()
                        jobs.append((sock,ip,Fernet(self.state['key'].encode()),packet))
            for job in jobs:
                threading.Thread(target=self._dial,args=job,daemon=True).start()
            try:
                conn,(ip,_) = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                with self.lock:
                    if self.sock is sock:
                        self._stop()
                        self.error='Waiting for network'
                break
            with self.lock:
                now = time.monotonic()
                while recent and recent[0][0]<=now-1:
                    recent.popleft()
                if (self.sock is not sock or len(self.inbound)>=12 or len(recent)>=48
                        or sum(addr==ip for addr in self.inbound.values())>=2
                        or sum(addr==ip for _,addr in recent)>=5):
                    conn.close()
                    continue
                recent.append((now,ip))
                self.inbound[conn] = ip
            threading.Thread(target=self._incoming,args=(sock,conn,ip),daemon=True).start()
