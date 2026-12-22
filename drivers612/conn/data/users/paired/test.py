import paired as p, unittest, tempfile, subprocess
from unittest.mock import patch,Mock
from pathlib import Path
S='PHONE2'
def sample(count=1):
 return f"""boot
00000000-0000-0000-0000-000000000000
reason
warm
release
6.12.81
build
230
success
{count}
fail
0
ap
1
packets
rmnet_data0: 12 33
ipa
act_clnt=2
votes
---- Active Clients Table ----
x 2 SIMPLE
Total active clients count: 2
wake
available 2 1
usb_notify 44
uptime
0.00
end
00000000-0000-0000-0000-000000000000
"""
class T(unittest.TestCase):
 def test_compare(self):
    a=p.parse(sample())
    for change,rc in [({},0),({'wake':'unavailable'},2),({'ipa':'unavailable'},2),({'success':1},2),({'fail':1},1),({'ap':0},1),({'boot':'new'},1),({'success':0},2)]:
        self.assertEqual(p.compare(a,dict(p.parse(sample(2)),**change))[0],rc)
 def test_invalid(self):
    for drop in ['act_clnt=2','rmnet_data0: 12 33','available','Total active clients count: 2','end']:
        with self.assertRaises(ValueError):p.parse(sample().replace(drop,''))
 def test_lease(self):
    with patch.dict(p.sys.modules,{'lib':Mock(lease_of=Mock(return_value=None))}),patch.object(p.subprocess,'run') as r:
        for s in (S,'OTHERPHONE','PHONE2'):
            with self.assertRaises(ValueError):p.capture(s)
        r.assert_not_called()
 def test_partial(self):
    def partial(s,path):
        if path.name=='before':return sample()
        path.write_text(sample().replace('00000000-', '11111111-').split('ipa')[0])
        raise p.subprocess.CalledProcessError(1,'fixture')
    self.exercise(partial,1)
 def test_full(self):
    after=sample(2).replace('0.00\nend','47.00\nend')
    self.exercise([sample(),after],0)
    for seconds in ('0.00','40.00'):
        self.assertIn('uptime',self.exercise([sample(),after.replace('47.00',seconds)],2))
 def test_partial_diagnostics(self):
    after=sample(2).replace('0.00\nend','47.00\nend')
    for invalid in (after.replace('count: 2','count: -1'),
                    after.replace('act_clnt=2','act_clnt=4294967295'),
                    after.replace('x 2 SIMPLE','PROXY_CLK_VOTE -1 SPECIAL'),
                    after.replace('available 2 1','available 1 1')):
        with self.subTest(invalid=invalid):
            self.assertIn('incomplete',self.exercise([sample(),invalid],2))
            bad_before=invalid.replace('47.00','0.00')
            self.assertIn('incomplete',self.exercise([bad_before,after.replace('ap\n1','ap\n0')],1))
            for bad,term in [('ap','lost swlan0'),('fail','3 suspend failures')]:
                changed=invalid.replace('ap\n1','ap\n0') if bad=='ap' else invalid.replace('fail\n0','fail\n3')
                msg=self.exercise([sample(),changed],1)
                self.assertIn(term,msg)
                self.assertIn('incomplete',msg)
    lost=sample(2).replace('ap\n1','ap\n0').replace('fail\n0','fail\n3')
    msg=self.exercise([sample(),lost],1)
    for term in ('lost swlan0','3 suspend failures','uptime','incomplete'):
        self.assertIn(term,msg)
 def exercise(self,records,rc):
    with tempfile.TemporaryDirectory(dir='.') as tmp,patch.object(p,'USB') as u,patch.object(p,'lease'),patch.object(p,'capture',side_effect=records),patch.object(p.time,'sleep'),patch.object(p.time,'monotonic',side_effect=[1,3,44]):
        f=Mock()
        f.read_text.return_value=S
        f.parent.exists.side_effect=[True,False,True]
        u.glob.return_value=[f]
        result,msg=p.run(S,Path(tmp)/'out',30)
        self.assertEqual(result,rc,msg)
        return msg
 def test_wake_sources(self):
    awk=p.CMD.split("echo wake\n")[1].split("awk '")[1].split("' /sys/kernel/debug/wakeup_sources")[0]
    h="name active_count event_count wakeup_count expire_count active_since total_time max_time last_change prevent_suspend_time\n"
    active="IPA APPS 2 3 0 0 123 124 123 30 1\n"
    usb="usb_notify 1 1 0 0 44 44 44 1 0\n"
    idle="ipa 2 3 0 0 0 20 20 2 1\n"
    tail="deleted 2 3 0 0 0 12 7 0 0\n"
    def run(rows):
        return subprocess.check_output(['awk',awk],input=rows,text=True).strip()
    def endpoint(text):
        return p.parse(sample().replace('available 2 1\nusb_notify 44',text))
    a=endpoint(run(h+active+idle+tail))
    b=endpoint(run(h+usb+tail))
    rc,msg=p.compare(a,b)
    self.assertEqual(rc,2)
    for term in ('IPA APPS','123ms','usb_notify','44ms','cable','endpoint'):
        self.assertIn(term,msg)
    self.assertNotIn('ipa 0',a['wake'])
    self.assertIn('none',p.compare(endpoint(run(h+idle+tail)),b)[1])
    for src in ('',h,h+tail,h+active,h+active+tail+idle,
                h+active+tail.replace('0 12','1 12'),h+active+tail.replace('7 0','7 1'),
                h.replace('active_since','oops')+usb+tail,
                'name active_since total_time max_time\nIPA 3 3 3\ndeleted 0 0 0\n'):
        with self.subTest(src=src):
            self.assertEqual(run(src),'unavailable')
    for row in (usb.replace('1 1 0 0','1 1 0 9'),active.replace('123','bad'),idle.replace(' 20 20',' 20'),
                active.replace('124','1'),active.replace('2 3','0 0'),
                active.replace('2 3','4 3'),idle.replace('20 20','20 21'),
                active.replace('2 3','18446744073709551616 18446744073709551616'),
                active.replace('2 3','9007199254740993 9007199254740992')):
        with self.subTest(row=row):
            self.assertEqual(run(h+row+tail),'unavailable')
    tabbed=(h+active+tail).replace(' ','\t').replace('IPA\tAPPS','IPA APPS    ')
    self.assertEqual(run(tabbed),'available 2 1\nIPA APPS 123')
    self.assertEqual(run(h+active.replace('2 3','18446744073709551614 18446744073709551615')+tail),
                     'available 2 1\nIPA APPS 123')
    for bad in ['available 1 0','available 1 1\nusb_notify 44','available 2 2\na 1\nb 2','availablex','available 2 1','available 2 0\nusb_notify 44','available 0 0','available 1 1\na 0','available 1 1\na -1','unavailable\na 22']:
        with self.subTest(bad=bad), self.assertRaises(ValueError):endpoint(bad)
 def test_inventory(self):
    for total in range(2,10):
        for active in range(total):
            rows=''.join(f'\nsource {i} {i+1}' for i in range(active))
            capture=f'available {total} {active}'+rows
            self.assertEqual(p.wake_summary(capture),', '.join(f'source {i}={i+1}ms' for i in range(active)) or 'none')
            for mismatch in (active+1,active-1):
                with self.assertRaises(ValueError):
                    p.wake_summary(f'available {total} {mismatch}'+rows)
 def test_ip(self):
    pipeline=p.CMD[p.CMD.index('echo ap;'):p.CMD.index('echo packets')]
    setup=p.CMD.split('echo boot;')[0]
    def run(record,status=0):
        script=setup+'ip(){ printf "%s\\n" "$record"; return "$status"; }\n'+pipeline
        return subprocess.run(['bash','-c',script],env={'record':record,'status':str(status)},
                              capture_output=True,text=True)
    good='17: swlan0    inet 192.0.2.1/24 brd 192.0.2.255 scope global swlan0'
    for ip,ap in [(good,1),(good+'\\       valid_lft forever preferred_lft forever',1),
                  (good.replace('swlan0','wlan0'),0),('',0)]:
        result=run(ip)
        self.assertEqual((result.returncode,result.stdout),(0,f'ap\n{ap}\n'))
    for record in ('17: swlan0 inet',good.replace('/24','/33'),good.replace('192','300'),
                   good+' valid_lft 0sec preferred_lft 0sec'):
        self.assertNotEqual(run(record).returncode,0)
    for record in ('',good):
        self.assertNotEqual(run(record,1).returncode,0)
 def test_votes(self):
    for kind in ('SIMPLE','ENDPOINT','RESOURCE','SPECIAL'):
        p.parse(sample().replace('x 2 SIMPLE',f'IPA APPS                                 2   {kind}\n'))
    p.parse(sample().replace('x 2 SIMPLE','').replace('count: 2','count: 0'))
    for row in ('x -1 SPECIAL','x 4294967295 SIMPLE','x 1 UNKNOWN','garbage'):
        with self.assertRaises(ValueError):p.parse(sample().replace('x 2 SIMPLE',row))
    for raw in (sample().replace('count: 2','count: -1'),
                sample(4294967296),sample().replace('fail\n0','fail\n4294967296'),
                sample().replace('act_clnt=2','act_clnt=4294967295'),
                sample().replace('ap\n1','ap\n2')):
        with self.assertRaises(ValueError):p.parse(raw)
 def test_identity(self):
    a=p.parse(sample().replace('0.00\nend','130.00\nend'))
    b=p.parse(sample(2).replace('0.00\nend','220.00\nend'))
    for change in ({'build':'231'},{'release':'6.12.97'},{'uptime':120}):
        self.assertEqual(p.compare(a,dict(b,**change))[0],2)
    self.assertEqual(p.compare(dict(a,success=4294967295),dict(b,success=0))[0],2)
    rc,msg=p.compare(a,dict(b,success=0,fail=1))
    self.assertEqual(rc,1)
    self.assertIn('reset',msg)
    self.assertIn('1 suspend failures',msg)
def brackets(text,extra=''):
    states='rmnet_ipa0 1 mq rmnet_data0 1 mq '+extra
    fields=states.split()
    def tagged(tag):
        return [tag+' '+' '.join(fields[i:i+3]) for i in range(0,len(fields),3)]
    result=[]
    for line in text.splitlines():
        if line.startswith('E '):result+=tagged('POST')
        result.append(line)
        if line.startswith('S '):result+=tagged('PRE')
    return '\n'.join(result)
def stream(kind):
    rows=['NO_TRACE','BEGIN 8 kernel 1234']
    for i in range(8):
        rows.extend([f'S {i} {i}',f'D rmnet_ipa0 0 {0 if kind=="ipa" else i} 0 0 0 0',f'D rmnet_data0 0 {0 if kind=="vnd" else i} 0 0 0 0',f'Q rmnet_data0 root {int(kind=="vnd")} mq 0:',f'Q rmnet_ipa0 root {int(kind=="ipa")} mq 0:',f'E {i}.1'])
    return brackets('\n'.join(rows+['END']))
class Sim(unittest.TestCase):
 def test_findings(self):
    for k,out in [('ipa','KERNEL_IPA_TX_BACKLOG'),('vnd','TX_BACKLOG_UNATTRIBUTED'),('normal','INCONCLUSIVE')]:
        self.assertEqual(p.review(stream(k),'rmnet_data0',0,7)[1],out)
 def test_missing(self):
    for s in [stream('ipa')[:-4],stream('ipa').replace('S 3 3','S 3 3.5'),stream('ipa').replace('NO_TRACE','TRACE'),stream('ipa').replace('Q rmnet_data0 root 0 mq 0:\n','')]:
        with self.assertRaises((ValueError,StopIteration)):p.review(s,'rmnet_data0',0,7)
 def test_readonly(self):
    for cmd in (p.STREAM,p.CMD):
        p.subprocess.run(['bash','-n'],input=cmd,text=True,check=True)
        self.assertNotRegex(cmd,r'trac(e|ing)|\b(mkdir|rmdir|tee|touch|ping|input|settings|setprop)\b|>\s*/')
    self.assertEqual(p.LAB,{'PHONE1','DAILYPHONE'})
 def test_complete_dir(self):
    with tempfile.TemporaryDirectory(dir='.') as tmp:
        folder=Path(tmp)
        before=sample().replace('ap\n1','ap\n0').replace('12 33','0 0')
        after=before.replace('0 0\nipa','0 119\nipa').replace('uptime\n0.00','uptime\n120.00')
        (folder/'sim-before').write_text(before)
        (folder/'sim-after').write_text(after)
        data=stream('ipa').replace('BEGIN 8 kernel','BEGIN 120 6.12.81')
        rows=data.splitlines()[:-1]
        for i in range(8,120):
            rows.extend([f'S {i} {i}','PRE rmnet_data0 1 mq','PRE rmnet_ipa0 1 mq','D rmnet_ipa0 0 0 0 0 0 0',f'D rmnet_data0 0 {i} 0 0 0 0','Q rmnet_data0 root 0 mq 0:','Q rmnet_ipa0 root 1 mq 0:','POST rmnet_data0 1 mq','POST rmnet_ipa0 1 mq',f'E {i}.1'])
        boot='BOOT '+p.parse(before)['boot']
        raw='\n'.join([boot]+rows+['END',boot,'CAPTURED rmnet_data0'])
        (folder/'samples').write_text(raw)
        for text in [raw.replace(boot,'BOOT foreign',1),raw.replace(boot,'BOOT foreign'),
                     raw[:-1],raw.replace('S 119 119','S 119 118.05').replace('E 119.1','E 118.1'),
                     raw.replace('6.12.81','6.12.97'),'\n'.join(rows+['END'])]:
            with self.assertRaises(ValueError):
                p.bound_stream(p.parse(before),p.parse(after),text,'rmnet_data0')
        for a,b in [(sample(),after),(before,sample().replace('uptime\n0.00','uptime\n120.00')),
                    (before.replace('uptime\n0.00','uptime\n1.00'),after),
                    (before,after.replace('120.00','119.00'))]:
            with self.assertRaises(ValueError):
                p.bound_stream(p.parse(a),p.parse(b),raw,'rmnet_data0')
        self.assertEqual(p.review_dir(folder,'rmnet_data0',0,7)[1],'KERNEL_IPA_TX_BACKLOG')
        for damaged in (raw.rsplit('\n',1)[0],raw.replace('CAPTURED rmnet_data0','CAPTURED rmnet_data1')):
            with self.assertRaises(ValueError):
                p.bound_stream(p.parse(before),p.parse(after),damaged,'rmnet_data0')
        for left,right in [(before.replace('data0','data1'),after.replace('data0','data1')),
                           (before,after.replace('0 119','0 118')),
                           (before.replace('0 0\nipa','0 1\nipa'),after),
                           (before.replace('\nipa\n','\nrmnet_data0: 0 0\nipa\n'),after)]:
            with self.assertRaises(ValueError):
                p.bound_stream(p.parse(left),p.parse(right),raw,'rmnet_data0')
        down=raw.replace('PRE rmnet_data0','PRE rmnet_data1 0 noqueue\nPRE rmnet_data0').replace('POST rmnet_data0','POST rmnet_data1 0 noqueue\nPOST rmnet_data0').replace('\nD rmnet_data0','\nD rmnet_data1 3 2 0 0 0 0\nD rmnet_data0')
        def endpoint(text):
            return p.parse(text.replace('\nipa\n','\nrmnet_data1: 3 2\nipa\n'))
        a,b=endpoint(before),endpoint(after)
        self.assertEqual(p.review(p.bound_stream(a,b,down,'rmnet_data0')[0],'rmnet_data0',0,7)[1],'KERNEL_IPA_TX_BACKLOG')
        b['packets']=b['packets'].replace('3 2','3 3')
        with self.assertRaises(ValueError):p.bound_stream(a,b,down,'rmnet_data0')
        (folder/'sim-after').write_text(sample().replace('00000000-','11111111-'))
        self.assertTrue(p.review_dir(folder,'rmnet_data0',0,7)[1].startswith('REBOOT'))
 def test_sim_window(self):
    raw=stream('ipa')
    v='rmnet_data0'
    competing=raw.replace('Q rmnet_data0','D rmnet_data1 0 0 0 0 0 0\nQ rmnet_data1 root 1 mq 0:\nQ rmnet_data0')
    competing=competing.replace('PRE rmnet_data0','PRE rmnet_data1 1 mq\nPRE rmnet_data0').replace('POST rmnet_data0','POST rmnet_data1 1 mq\nPOST rmnet_data0')
    self.assertEqual(p.review(competing,v,0,7)[1],'MIXED_BEARERS')
    self.assertEqual(p.review(competing.replace('Q rmnet_data1 root 1 mq 0:\n',''),v,0,7)[1],'MISSING_BEARER_QUEUE')
    self.assertEqual(p.review(competing.replace('data1 root 1','data1 root 0'),v,0,7)[1],'KERNEL_IPA_TX_BACKLOG')
    event=raw
    for i in range(1,7):event=event.replace(f'D {v} 0 {i} ',f'D {v} 0 0 ')
    self.assertEqual(p.review(event,v,0,7.01)[1],'INCONCLUSIVE')
    self.assertEqual(p.review(event,v,0,7.1)[1],'KERNEL_IPA_TX_BACKLOG')
    with self.assertRaises(ValueError):
        p.review(raw.replace('S 7 7','S 7 6.6').replace('E 7.1','E 6.7'),v,0,6.7)
 def test_idle_vnds(self):
    raw=stream('ipa')
    v='rmnet_data0'
    for i in range(1,11):
        dev=f'rmnet_data{i}'
        for tag in ('PRE','POST'):
            raw=raw.replace(tag+' '+v,tag+' '+dev+' 0 noop\n'+tag+' '+v)
        raw=raw.replace('D '+v,'D '+dev+' 1 0 0 0 0 0\nD '+v)
    self.assertEqual(p.review(raw,v,0,7)[1],'KERNEL_IPA_TX_BACKLOG')
    for bad in [raw.replace('PRE rmnet_data1 0 noop\n','',1),
                raw.replace('POST rmnet_data1 0 noop','POST rmnet_data1 1 noop',1),
                raw.replace('POST rmnet_data1 0 noop','POST rmnet_data1 0 mq',1),
                raw.replace('D rmnet_data1 1','D rmnet_data1 0',1),
                raw.replace('POST rmnet_data1','POST rmnet_data1 0 noop\nPOST rmnet_data1',1),
                raw.replace('rmnet_data0 1 mq','rmnet_data0 0 mq'),
                raw.replace('rmnet_ipa0 1 mq','rmnet_ipa0 0 mq'),
                raw.replace('Q rmnet_data0 root 0 mq 0:\n','')]:
        with self.assertRaises(ValueError):p.review(bad,v,0,7)
    for change in ('1 noop','0 mq'):
        self.assertEqual(p.review(raw.replace('0 noop',change),v,0,7)[0],2)
 def test_admin_filter(self):
    awk=p.STREAM.split("ip -o link show | awk -v tag=",1)[1].split("'")[1]
    src=('2: rmnet_data1@rmnet_ipa0: <NOARP,LOWER_UP> mtu 1500 qdisc noop state DOWN link/ether secret\n'
         '3: rmnet_data0: <UP,LOWER_UP> mtu 1500 qdisc mq state UNKNOWN link/ether secret\n'
         '4: wlan0: <UP> mtu 1500 qdisc mq state UP link/ether secret\n')
    def run(text):return p.subprocess.run(['awk','-v','tag=PRE',awk],input=text,text=True,capture_output=True)
    self.assertEqual(run(src).stdout,'PRE rmnet_data1 0 noop\nPRE rmnet_data0 1 mq\n')
    carrier=run('3: rmnet_data1@rmnet_ipa0: <NO-CARRIER,NOARP,UP> mtu 1500 qdisc noqueue state DOWN\n')
    self.assertEqual(carrier.returncode,0)
    self.assertEqual(carrier.stdout,'PRE rmnet_data1 1 noqueue\n')
    for text in (src.replace('qdisc mq',''),src.replace('<UP,LOWER_UP>','UP')):
        self.assertNotEqual(run(text).returncode,0)
 def test_root_inventory(self):
    raw=stream('ipa')
    v='rmnet_data0'
    for name in ('rmnet_data0','rmnet_ipa0'):
        with self.assertRaises(ValueError):
            p.review(raw.replace('Q '+name+' root','Q '+name+' :1'),v,0,7)
    other=raw.replace('Q rmnet_data0','D rmnet_data1 0 0 0 0 0 0\nQ rmnet_data1 :1 0 fq_codel 0:\nQ rmnet_data0')
    other=other.replace('PRE rmnet_data0','PRE rmnet_data1 1 mq\nPRE rmnet_data0').replace('POST rmnet_data0','POST rmnet_data1 1 mq\nPOST rmnet_data0')
    with self.assertRaisesRegex(ValueError,'missing root'):p.review(other,v,0,7)
 def test_egress_headers(self):
    awk=p.STREAM.split("tc -s qdisc show | awk '")[1].split("'")[0]
    def run(data):
        return p.subprocess.run(['awk',awk],input=data,text=True,capture_output=True)
    root='qdisc mq 0: dev rmnet_data0 root refcnt 2\n'
    child='qdisc fq_codel 0: dev rmnet_data0 parent :1 limit 10p\n'
    stats=' backlog 0b 0p requeues 0\n'
    skip='qdisc clsact ffff: dev rmnet_data0 parent ffff:fff1\nqdisc ingress ffff: dev rmnet_data0 parent ffff:fff1\n'
    result=run(root+stats+child+stats+skip)
    self.assertEqual(result.returncode,0)
    self.assertEqual(result.stdout,'Q rmnet_data0 root 0 mq 0:\nQ rmnet_data0 :1 0 fq_codel 0:\n')
    for bad in (root,root+child+stats,root+stats+child,child+skip,
                root.replace('root refcnt 2','parent')+stats,
                root.replace('root refcnt 2','')+stats,
                root+stats.replace('0p','0'),root+stats+stats):
        with self.subTest(bad=bad):self.assertNotEqual(run(bad).returncode,0)
 def test_session(self):
    def stage(_,folder,vnd):
        folder.mkdir()
        for name in ('sim-before','sim-after'):
            (folder/name).write_text(sample().replace('ap\n1','ap\n0'))
        return 2,'review'
    def standby(_,folder,n):
        folder.mkdir()
        (folder/'before').write_text(sample())
        return 0,'endpoints'
    with tempfile.TemporaryDirectory(dir='.') as tmp, patch.object(p,'lease'), patch.object(p,'sim',side_effect=stage), patch.object(p,'run',side_effect=standby), patch('builtins.input',return_value=''):
        self.assertEqual(p.session('PHONE1', Path(tmp)/'pair','rmnet_data0')[0],2)
    with patch.object(p,'lease'), patch.object(p,'sim',return_value=(1,'reboot')), patch.object(p,'run') as ap, tempfile.TemporaryDirectory(dir='.') as tmp:
        self.assertEqual(p.session('PHONE1',Path(tmp)/'pair','rmnet_data0')[0],1)
        ap.assert_not_called()
if __name__=='__main__':unittest.main()
