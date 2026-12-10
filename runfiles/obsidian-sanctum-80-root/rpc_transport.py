"""Private loopback RPC transport. A failed request is never sent twice."""
from dataclasses import dataclass, field
import http.client
import json
import threading
import time


@dataclass
class _Slot:
    lock: object = field(default_factory=threading.Lock)
    connection: object = None


class PersistentRPC:
    def __init__(self, port, names, *, connection_factory=http.client.HTTPConnection,
                 timeout=15, max_response_bytes=8*1024*1024):
        if not isinstance(port,int) or not 1<=port<=65535:raise ValueError('Invalid owned RPC port')
        self.port=port;self.names=frozenset(names);self.factory=connection_factory
        self.timeout=timeout;self.max_response_bytes=max_response_bytes
        self.guard=threading.Lock();self.slots={};self.serial=0;self.closed=False
        self.stats={'requests':0,'connections_created':0,'responses':0,'transport_errors':0,'server_closes':0,'automatic_retries':0}

    def _count(self,key):
        with self.guard:self.stats[key]+=1

    def call(self,method,params=None):
        params={} if params is None else params
        name=params.get('char')
        if name is not None and name not in self.names:raise ValueError('RPC character is outside the owned roster')
        key=name if name is not None else '__control__'
        with self.guard:
            if self.closed:raise RuntimeError('RPC transport is closed')
            slot=self.slots.setdefault(key,_Slot());self.serial+=1;serial=self.serial
        deadline=time.monotonic()+self.timeout
        if not slot.lock.acquire(timeout=self.timeout):raise TimeoutError('Owned RPC channel is busy')
        try:
            with self.guard:
                if self.closed:raise RuntimeError('RPC transport is closed')
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('RPC budget expired before sending')
            if slot.connection is None:
                slot.connection=self.factory('127.0.0.1',self.port,timeout=remaining)
                self._count('connections_created')
            connection=slot.connection;connection.timeout=remaining
            if connection.sock is not None:connection.sock.settimeout(remaining)
            body=json.dumps({'jsonrpc':'2.0','id':serial,'method':method,'params':params}).encode()
            self._count('requests')
            connection.request('POST','/rpc',body,{'Content-Type':'application/json'})
            response=connection.getresponse()
            if response.status!=200:raise RuntimeError(f'Owned RPC returned HTTP {response.status}')
            data=bytearray()
            while True:
                remaining=deadline-time.monotonic()
                if remaining<=0:raise TimeoutError('RPC response budget expired; action outcome is unknown')
                if connection.sock is not None:connection.sock.settimeout(remaining)
                chunk=response.read1(min(65536,self.max_response_bytes+1-len(data)))
                if not chunk:break
                data.extend(chunk)
                if len(data)>self.max_response_bytes:raise ValueError('RPC response exceeds the bounded body size')
            value=json.loads(data)
            if not isinstance(value,dict) or value.get('id')!=serial:raise ValueError('RPC response identity does not match its request')
            if 'result' not in value and 'error' not in value:raise ValueError('RPC response has no outcome')
            if response.will_close:
                connection.close();slot.connection=None;self._count('server_closes')
            self._count('responses')
            return value
        except Exception:
            self._count('transport_errors')
            if slot.connection is not None:slot.connection.close();slot.connection=None
            raise
        finally:
            slot.lock.release()

    def evidence(self):
        with self.guard:return {'port':self.port,'names':sorted(self.names),'channels':len(self.slots),'closed':self.closed,**self.stats}

    def close(self):
        with self.guard:self.closed=True;slots=list(self.slots.values())
        for slot in slots:
            with slot.lock:
                if slot.connection is not None:slot.connection.close();slot.connection=None
