"""No real sockets, game processes or native RPCs are used by these tests."""
from concurrent.futures import ThreadPoolExecutor
import json
import unittest
from rpc_transport import PersistentRPC


class Socket:
    def settimeout(self,value):pass


class Response:
    status=200
    will_close=False
    def __init__(self,connection,body):self.connection=connection;self.body=body
    def read1(self,n):
        part=self.body[:min(n,17)];self.body=self.body[len(part):]
        if not part:self.connection.busy=False
        return part


class Connection:
    def __init__(self,factory,host,port,timeout):
        self.factory=factory;self.host=host;self.port=port;self.timeout=timeout
        self.sock=Socket();self.busy=False;self.closed=False;self.sent=[]
    def request(self,method,path,body,headers):
        if self.busy:raise AssertionError('Concurrent HTTP requests interleaved on one channel')
        self.busy=True;self.request_value=json.loads(body);self.sent.append(self.request_value)
    def getresponse(self):
        mode=self.factory.modes.pop(0) if self.factory.modes else 'okay'
        if mode=='timeout':raise TimeoutError('server may have accepted this mutation')
        serial=self.request_value['id']+(1 if mode=='wrong_id' else 0)
        if mode=='oversize':body=b'x'*100
        else:body=json.dumps({'jsonrpc':'2.0','id':serial,'result':self.request_value['params']}).encode()
        return Response(self,body)
    def close(self):self.closed=True;self.busy=False


class Factory:
    def __init__(self,*modes):self.modes=list(modes);self.connections=[]
    def __call__(self,host,port,timeout):
        c=Connection(self,host,port,timeout);self.connections.append(c);return c


class TransportTests(unittest.TestCase):
    def make(self,*modes,**kwargs):
        f=Factory(*modes);p=PersistentRPC(19102,['Ascot','Balfour'],connection_factory=f,**kwargs)
        self.addCleanup(p.close);return p,f
    def test_reuses_one_channel_and_preserves_payload(self):
        p,f=self.make()
        for i in range(20):
            args={'char':'Ascot','code':f'return {i}'}
            self.assertEqual(p.call('script.eval',args)['result'],args)
        self.assertEqual(len(f.connections),1)
        self.assertEqual([x['id'] for x in f.connections[0].sent],list(range(1,21)))
    def test_unknown_mutation_is_not_retried(self):
        p,f=self.make('timeout')
        with self.assertRaises(TimeoutError):p.call('script.eval',{'char':'Ascot','code':'perform_once()'})
        self.assertEqual(sum(len(c.sent) for c in f.connections),1)
        self.assertTrue(f.connections[0].closed)
        self.assertEqual(p.evidence()['automatic_retries'],0)
        p.call('script.eval',{'char':'Ascot','code':'return observed_state()'})
        self.assertEqual(len(f.connections),2)
    def test_wrong_response_id_is_rejected_without_resend(self):
        p,f=self.make('wrong_id')
        with self.assertRaises(ValueError):p.call('script.eval',{'char':'Ascot'})
        self.assertEqual(len(f.connections[0].sent),1)
        self.assertTrue(f.connections[0].closed)
    def test_foreign_actor_is_rejected_before_any_connection(self):
        p,f=self.make()
        with self.assertRaises(ValueError):p.call('script.eval',{'char':'OtherRealmActor'})
        self.assertFalse(f.connections)
    def test_body_limit_closes_channel(self):
        p,f=self.make('oversize',max_response_bytes=50)
        with self.assertRaises(ValueError):p.call('script.eval',{'char':'Ascot'})
        self.assertTrue(f.connections[0].closed)
    def test_closed_transport_does_not_reopen(self):
        p,f=self.make();p.close()
        with self.assertRaises(RuntimeError):p.call('script.eval',{'char':'Ascot'})
        self.assertFalse(f.connections)
    def test_concurrent_calls_use_separate_serialized_actor_channels(self):
        p,f=self.make()
        with ThreadPoolExecutor(max_workers=5) as workers:
            values=list(workers.map(lambda i:p.call('script.eval',{'char':'Ascot' if i%2 else 'Balfour','code':str(i)})['result']['code'],range(100)))
        self.assertEqual(values,[str(i) for i in range(100)])
        self.assertEqual(len(f.connections),2)
        self.assertEqual(p.evidence()['responses'],100)


if __name__=='__main__':unittest.main()
