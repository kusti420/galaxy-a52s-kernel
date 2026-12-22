import probe as p, unittest, tempfile, subprocess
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
    with patch.object(p.lib,'db'),patch.object(p.lib,'lease_of',return_value=None),patch.object(p.subprocess,'run') as r:
        for s in (S,'daily'):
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
unittest.main()
