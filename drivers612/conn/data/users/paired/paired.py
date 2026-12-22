"""Read-only lab capture. Lease first. Session starts on cellular with hotspot off."""
import argparse,re,shlex,subprocess,sys,time
from pathlib import Path
H=Path.home()
sys.path.insert(0,str(H/'agents/hub'))
import math
LAB={'PHONE1','DAILYPHONE'}
CHECK=H/'agents/claude-handoff/.agents/skills/adb-access/scripts/check'
USB=Path('/sys/bus/usb/devices')
CMD=r"""
set -e
set -o pipefail
echo boot; cat /proc/sys/kernel/random/boot_id
echo reason; getprop ro.boot.bootreason
echo release; uname -r
echo build; getprop ro.build.version.incremental
echo success; cat /sys/power/suspend_stats/success
echo fail; cat /sys/power/suspend_stats/fail
echo ap; ip -o -4 addr show up | awk '
$2=="swlan0" {
    if ($3!="inet" || split($4,v,"/")!=2 || v[2]!~/^[0-9]+$/ ||
        v[2]+0>32 || split(v[1],octet,/[.]/)!=4) bad=1
    for(i=1;i<=4;i++) if(octet[i]!~/^[0-9]+$/ || octet[i]+0>255) bad=1
    for(i=5;i<=NF;i++) if($i=="valid_lft" && $(i+1)=="0sec") bad=1
    found=1
}
END {if(bad) exit 2; print found+0}'
echo packets
awk '/rmnet_data[0-9]+:/ {print $1,$3,$11}' /proc/net/dev
if [ -r /sys/kernel/debug/ipa/stats ] && [ -r /sys/kernel/debug/ipa/active_clients ]; then
echo ipa; grep '^act_clnt=' /sys/kernel/debug/ipa/stats
echo votes; sed -n '/^---- Active Clients Table ----$/,/^Total active clients count:/p' /sys/kernel/debug/ipa/active_clients
else
echo ipa; echo unavailable
echo votes; echo unavailable
fi
echo wake
if [ -r /sys/kernel/debug/wakeup_sources ]; then
awk '
# Compare decimal strings exactly even beyond awk floating-point precision.
function gt(x,y) {
    return length(x)!=length(y) ? length(x)>length(y) : ("x" x)>("x" y)
}
NR==1 {
    schema="name active_count event_count wakeup_count expire_count active_since total_time max_time last_change prevent_suspend_time"
    if(NF!=split(schema,columns," ")) bad=1
    for(i=1;i<=NF;i++) if($i!=columns[i]) bad=1
    next
}
{
    # .81 wakeup.c prints four unsigned longs and five ktime_t values in ms.
    # Count from the right because a source name can contain spaces.
    k=NF-9
    if(k<1){bad=1; next}
    name=$1
    for(i=2;i<=k;i++) name=name " " $i
    for(i=1;i<=9;i++) {
        c[i]=$(k+i)
        if(c[i]!~/^(0|[1-9][0-9]*)$/ ||
           gt(c[i],i<=4 ? "18446744073709551615" : "9223372036854")) bad=1
    }
    if(gt(c[1],c[2]) || gt(c[3],c[2]) || gt(c[4],c[1]) ||
       gt(c[5],c[7]) || gt(c[7],c[6])) bad=1
    if(c[5]+0>0){
        if(!c[1]) bad=1
        rows[++n]=name " " c[5]
    }
}
END {
    # seq_next emits a final inactive aggregate, even when no source was deleted.
    if(NR<3 || bad || name!="deleted" || c[5]!=0 || c[8]!=0) print "unavailable"
    else {
        print "available",NR-1,n+0
        for(i=1;i<=n;i++) print rows[i]
    }
}' /sys/kernel/debug/wakeup_sources
else
echo unavailable
fi
echo uptime; cut -d" " -f1 /proc/uptime
echo end; cat /proc/sys/kernel/random/boot_id
"""
def require(ok,msg):
    if not ok: raise ValueError(msg)
def lease(s,seconds=34):
    require(s in LAB,'lab serial required')
    import lib
    c=lib.db()
    try:
        l=lib.lease_of(c,s)
        require(l and l['holder']==lib.me() and l['until']>time.time()+seconds and not lib.may_touch(c,lib.me(),s),'missing, wrong or short lease')
    finally: c.close()
def capture(s,path=None):
    lease(s)
    subprocess.run([CHECK,s],check=True,timeout=12)
    lease(s)
    result=subprocess.run([H/'.local/bin/adb','-H','127.0.0.1','-P','5037','-s',s,'shell','if [ "$(id -u)" = 0 ]; then sh -c '+shlex.quote(CMD)+'; else su -c '+shlex.quote(CMD)+'; fi'],text=True,timeout=20,stdout=subprocess.PIPE)
    if path is not None:path.write_text(result.stdout)
    result.check_returncode()
    return result.stdout
def validate_ipa(d):
    if d['ipa']=='unavailable' and d['votes']=='unavailable':return
    # .81 debugfs prints the signed atomic as %u in stats, %d in the
    # table. Separate reads can race, so never demand equal totals.
    stats=re.fullmatch(r'act_clnt=([0-9]+)',d['ipa'])
    require(stats and int(stats[1])<2**31,'IPA stats missing or wrapped')
    rows=d['votes'].splitlines()
    total=re.fullmatch(r'Total active clients count: ([0-9]+)',rows[-1])
    require(rows[0]=='---- Active Clients Table ----' and total and int(total[1])<2**31,
            'IPA vote table incomplete or invalid total')
    for row in rows[1:-1]:
        if not row.strip():continue
        fields=row.rsplit(None,2)
        require(len(fields)==3 and fields[2] in ('ENDPOINT','SIMPLE','RESOURCE','SPECIAL')
                and re.fullmatch('[0-9]+',fields[1]) and int(fields[1])<2**31,
                'invalid IPA vote row: '+row)
def parse(raw,*,standby=False):
    keys='boot reason release build success fail ap packets ipa votes wake uptime end'.split()
    parts=re.split('^(?:'+'|'.join(keys)+')$',raw,flags=re.M)
    require(re.findall('^(?:'+'|'.join(keys)+')$',raw,re.M)==keys,'missing or reordered capture fields')
    d=dict(zip(keys,map(str.strip,parts[1:])))
    require(all(v for k,v in d.items() if k not in ('ipa','votes','wake')),'empty field or no rmnet interface')
    require(d['boot']==d['end'] and re.fullmatch('[a-f0-9-]{36}',d['boot']),'boot changed during capture')
    for k in ('success','fail','ap'):
        require(re.fullmatch('[0-9]{1,10}',d[k]) and int(d[k])<2**32,k)
        d[k]=int(d[k])
    require(d['ap'] in (0,1) and re.fullmatch(r'[0-9]{1,14}\.[0-9]{1,6}',d['uptime']),'AP or uptime invalid')
    d['uptime']=float(d['uptime'])
    # Keep valid core readings when a diagnostic is corrupt. Other callers
    # (including SIM captures) retain the strict parser by default.
    for field in ('wake','ipa'):
        try:
            if field=='wake':
                require(d['wake'],'empty wake inventory')
                wake_summary(d['wake'])
            else:
                require(d['ipa'] and d['votes'],'empty IPA table')
                validate_ipa(d)
        except ValueError as exc:
            if not standby:raise
            d[field]='unavailable'
            d[field+'_error']=str(exc)
    require(re.fullmatch(r'rmnet_data\d+: \d+ \d+(?:\nrmnet_data\d+: \d+ \d+)*',d['packets']),'rmnet packet counts')
    return d
def wake_summary(text):
    if text=='unavailable':return text
    header,*sources=text.splitlines()
    m=re.fullmatch(r'available ([1-9][0-9]*) ([0-9]+)',header)
    # One or more sources plus the always-inactive deleted aggregate.
    require(m and int(m[1])>=2 and int(m[1])>len(sources)==int(m[2]),'wake inventory')
    active=[]
    for source in sources:
        name,_,ms=source.rpartition(' ')
        require(name.isprintable() and name.strip() and re.fullmatch('[1-9][0-9]*',ms)
                and int(ms)<=9223372036854,'wake source')
        active.append(f'{name}={ms}ms')
    return ', '.join(active) or 'none'
def compare(a,b,*,elapsed=None):
    findings=[]
    gaps=[]
    details=[]
    for label,r in (('before',a),('after',b)):
        for field in ('ipa','wake'):
            if r[field]=='unavailable':
                gaps.append(label+' '+r.get(field+'_error',field+' unavailable'))
    if a['boot']!=b['boot']:
        findings.append('REBOOT '+b['reason'])
    elif a['build']!=b['build'] or a['release']!=b['release']:
        gaps.append('inconsistent build or kernel')
    else:
        # /proc/uptime includes suspend and is truncated to centiseconds.
        span=b['uptime']-a['uptime']
        if span<0 or (elapsed is not None and span+.01<elapsed):
            gaps.append('uptime does not cover USB absence')
        if a['ap']!=1 or b['ap'] not in (0,1):
            gaps.append('invalid AP endpoints')
        elif not b['ap']:
            findings.append('hotspot lost swlan0 IPv4')
        ds,df=(b[k]-a[k] for k in ('success','fail'))
        if min(ds,df)<0:gaps.append('counter reset')
        if df>0:findings.append(f'{df} suspend failures')
        if ds==0 and df==0:gaps.append('no successful suspend')
        if df>0 or ds==0:
            details.append(f'Active endpoint sources (active_since) before unplug [{wake_summary(a["wake"])}], '
                     f'after replug [{wake_summary(b["wake"])}]. '
                     'These cable observations cannot identify an unplugged blocker.')
        if not findings and not gaps:
            return 0,f'{ds} suspend(s), IPA {a["ipa"]} -> {b["ipa"]}, endpoint observations only'
    issues=['incomplete: '+', '.join(gaps)] if gaps else []
    return (1 if findings else 2),'. '.join(findings+details+issues)
def run(s,out,n):
    require(30<=n<=600,'30..600 seconds')
    lease(s,n+180)
    port=next((p.parent for p in USB.glob('*/serial') if p.read_text().strip()==s),None)
    require(port,'USB port not found')
    out.mkdir(mode=0o700)
    def take(name):
        raw=capture(s,out/name)
        return parse(raw,standby=True)
    a=take('before')
    require(a['ap']==1,'hotspot must already have swlan0 IPv4')
    require(port.exists(),'lost USB before start')
    print(f'Unplug now, keep screen off for {n} seconds then reconnect to same port',flush=True)
    t=time.monotonic()
    while port.exists():
        require(time.monotonic()-t<40,'still connected, usb_notify prevents standby')
        time.sleep(.25)
    t=time.monotonic()
    while not port.exists():
        require(time.monotonic()-t<n+60,'no replug')
        time.sleep(.25)
    elapsed=time.monotonic()-t
    (out/'seconds').write_text(str(elapsed))
    time.sleep(6)
    try: b=take('after')
    except (ValueError,subprocess.CalledProcessError):
        if (out/'after').exists():
            match=re.match(r'boot\n([a-f0-9-]{36})\nreason\n([^\n]*)\n',(out/'after').read_text())
            if match and match[1]!=a['boot']:
                return 1,'REBOOT '+match[2]+' (incomplete telemetry)'
        raise
    rc,msg=compare(a,b,elapsed=elapsed)
    if elapsed<n:return (1 if rc==1 else 2),msg+'. incomplete: short USB absence'
    return rc,msg
STREAM=r"""
set -eu
set -o pipefail
n=120
echo "BOOT $(cat /proc/sys/kernel/random/boot_id)"
echo NO_TRACE
printf 'BEGIN %s %s %s\n' "$n" "$(uname -r)" "$(date +%s)"
admin_snapshot() {
    ip -o link show | awk -v tag="$1" '
        {
            name=$2
            sub(/:$/, "", name)
            sub(/@.*/, "", name)
            if(name !~ /^rmnet_(data[0-9]+|ipa0)$/) next
            if($3 !~ /^<[A-Za-z0-9_,-]*>$/) exit 2
            flags=$3
            gsub(/[<>]/, "", flags)
            up=(("," flags ",") ~ /,UP,/)
            if($4!="mtu" || $6!="qdisc" || $7 !~ /^[A-Za-z0-9_]+$/) exit 2
            print tag,name,up+0,$7
        }'
}
i=0
while [ "$i" -lt "$n" ]; do
    read -r start unused </proc/uptime
    echo "S $i $start"
    admin_snapshot PRE
    # No addresses, identifiers, packet content or process names.
    awk '/^[ ]*rmnet_(data[0-9]+|ipa0):/ {sub(/:$/,"",$1);print "D",$1,$3,$11,$4,$5,$12,$13}' /proc/net/dev
    tc -s qdisc show | awk '
        $1=="qdisc" {
            if(pending) exit 2
            target=0
            if($5 !~ /^rmnet_(data[0-9]+|ipa0)$/) next
            if($4!="dev") exit 2
            if($2=="ingress" || $2=="clsact") next
            if($6=="root") parent="root"
            else if($6=="parent" && $7 ~ /^[a-fA-F0-9]*:[a-fA-F0-9]+$/) parent=$7
            else exit 2
            target=1; pending=1; d=$5; kind=$2; handle=$3
            next
        }
        target && $1=="backlog" {
            if(!pending || $3 !~ /^[0-9]+p$/) exit 2
            sub(/p$/,"",$3)
            print "Q",d,parent,$3,kind,handle
            pending=0
        }
        END {if(pending) exit 2}'
    admin_snapshot POST
    read -r end unused </proc/uptime
    echo "E $end"
    i=$((i+1))
    if [ "$i" -lt "$n" ]; then sleep 0.65; fi
done
echo END
echo "BOOT $(cat /proc/sys/kernel/random/boot_id)"
"""
def number(s):
    require(re.fullmatch(r'[0-9]{1,20}', s), 'invalid counter')
    return int(s)


def series(text):
    lines = iter(text.splitlines())
    trace = next(lines)
    require(trace == 'NO_TRACE', 'trace status')
    tag, count, kernel, epoch = next(lines).split()
    require(tag == 'BEGIN' and number(epoch) > 0 and 3 <= number(count) <= 2400, 'header')
    samples = []
    end = -1
    previous = {}
    for i in range(int(count)):
        tag, index, ts = next(lines).split()
        t = float(ts)
        require(tag == 'S' and number(index) == i and math.isfinite(t) and t >= 0, 'sample')
        if samples:
            # /proc/uptime is truncated to centiseconds. Sleep starts after E.
            require(t-end >= .64-1e-6 and t-samples[-1][0] <= 1.00001, 'sampling gap')
        dev, queues, topology = {}, {}, {}
        pre,post={},{}
        while True:
            kind, name, *values = next(lines).split()
            if kind == 'E':
                end = float(name)
                require(not values and 0 <= end-t <= .25, 'slow sample')
                break
            require(re.fullmatch('rmnet_(data[0-9]+|ipa0)', name), 'bad device')
            if kind in ('PRE','POST'):
                require((not dev and not post) if kind=='PRE' else bool(dev),'admin order')
                states=pre if kind=='PRE' else post
                require(name not in states and len(values)==2 and values[0] in ('0','1')
                        and re.fullmatch('[A-Za-z0-9_]+',values[1]),'invalid admin state')
                states[name]=(values[0]=='1',values[1])
                continue
            require(not post,'data after admin snapshot')
            if kind == 'D':
                require(name not in dev and len(values) == 6, 'duplicate or invalid device')
                dev[name] = tuple(map(number, values))
                require(all(x >= y for x,y in zip(dev[name], previous.get(name, ()))), 'reset')
            else:
                require(kind == 'Q' and name in dev and len(values) == 4, 'queue')
                parent, packets, discipline, handle = values
                require(re.fullmatch('[a-zA-Z0-9_]+',discipline) and
                        re.fullmatch('[a-fA-F0-9]*:',handle),'qdisc')
                topology[name,parent] = discipline, handle
                require(parent == 'root' or re.fullmatch('[a-fA-F0-9]*:[a-fA-F0-9]+',parent),'parent')
                require(parent not in queues.setdefault(name, {}), 'duplicate queue')
                queues[name][parent] = number(packets)
        require(pre==post and pre.keys()==dev.keys(),'missing or racing admin state')
        require(not samples or samples[-1][5]==pre,'admin state change')
        for d,(up,qdisc) in pre.items():
            if not up:
                require(not previous or previous[d]==dev[d],'down bearer counters moved')
                require(not any(queues.get(d,{}).values()),'down bearer queued')
            if 'root' in queues.get(d,{}):
                require(topology[d,'root'][0]==qdisc,'qdisc differs from link')
        require(all('root' in q for q in queues.values()),'qdisc missing root')
        require('rmnet_ipa0' in dev and 'rmnet_ipa0' in queues, 'missing IPA')
        require(not previous or previous.keys() == dev.keys(), 'interface change')
        require(not samples or samples[-1][3] == topology, 'queue change')
        require(pre['rmnet_ipa0'][0],'IPA down')
        samples.append((t, dev, queues, topology, end, pre))
        previous = dev
    require(list(lines)==['END'],'missing completion or trailing data')
    return samples
def bound_stream(a,b,raw,vnd):
    require(a['build']==b['build'] and a['release']==b['release'],'build changed')
    require(a['ap']==b['ap']==0,'hotspot active during SIM stage')
    lines=raw.splitlines()
    require(re.fullmatch('rmnet_data[0-9]+',vnd) and lines and lines[-1]=='CAPTURED '+vnd,
            'missing completion or different capture VND')
    lines.pop()
    require(len(lines)>4 and a['boot']==b['boot'] and lines[0]==lines[-1]=='BOOT '+a['boot'],
            'missing or mismatched SIM stream boot')
    text='\n'.join(lines[1:-1])
    rows=series(text)
    require(len(rows)==120,'sample count')
    require(lines[2].split()[2]==a['release'],'kernel mismatch')
    require(a['uptime']<=rows[0][0] and rows[-1][4]<=b['uptime'],
            'samples outside endpoint uptimes')
    require(all(vnd in r[2] and r[5][vnd][0] for r in rows),'missing VND queue')
    def packets(endpoint):
        counts={}
        for line in endpoint['packets'].splitlines():
            name,rx,tx=line.split()
            dev=name.removesuffix(':')
            require(dev not in counts,'duplicate endpoint interface')
            counts[dev]=(number(rx),number(tx))
        return counts
    before,after=packets(a),packets(b)
    require(before.keys()==after.keys()==set(rows[0][1])-{'rmnet_ipa0'},'endpoint interface change')
    for dev in before:
        if not rows[0][5][dev][0]:
            require(before[dev]==after[dev],'down bearer changed at endpoints')
        for i in (0,1):
            require(before[dev][i]<=rows[0][1][dev][i] and rows[-1][1][dev][i]<=after[dev][i],
                    'stream counters outside endpoints '+dev)
    return text,rows

def sim(s,out,vnd):
    require(re.fullmatch('rmnet_data[0-9]+',vnd),'select active rmnet_dataN')
    lease(s,210)
    out.mkdir(mode=0o700)
    a=parse(capture(s,out/'sim-before'))
    require(a['ap']==0,'hotspot active before SIM stage')
    lease(s,180)
    cmd='if [ "$(id -u)" = 0 ]; then sh -c '+shlex.quote(STREAM)+'; else su -c '+shlex.quote(STREAM)+'; fi'
    with (out/'samples').open('w') as f:
        proc=subprocess.run([H/'.local/bin/adb','-H','127.0.0.1','-P','5037','-s',s,'shell',cmd],stdout=f,timeout=140)
    b=parse(capture(s,out/'sim-after'))
    if a['boot']!=b['boot']:return 1,'REBOOT '+b['reason']
    proc.check_returncode()
    # Bind the selected bearer only after a successful shell exit. Never
    # treat a failed transport's partial stdout as a complete capture.
    with (out/'samples').open('a') as f:
        f.write('CAPTURED '+vnd+'\n')
    _,rows=bound_stream(a,b,(out/'samples').read_text(),vnd)
    return 2,f'OBSERVED boot seconds {rows[0][0]}..{rows[-1][4]}. Run review with independent stall timing. DFC unavailable'
def review_dir(folder,vnd,start,end):
    a,b=[parse((folder/name).read_text()) for name in ('sim-before','sim-after')]
    if a['boot']!=b['boot']:return 1,'REBOOT '+b['reason']
    text,_=bound_stream(a,b,(folder/'samples').read_text(),vnd)
    return review(text,vnd,start,end)
def review(text,vnd,start,end):
    rows=series(text)
    require(rows[0][0]<=start<end<=rows[-1][4],'outside capture')
    w=[r for r in rows if start<=r[0] and r[4]<=end]
    require(len(w)>=5 and w[-1][0]-w[0][0]>=3,'short window')
    ipa='rmnet_ipa0'
    require(vnd.startswith('rmnet_data') and all(vnd in r[2] and r[5][vnd][0] for r in w),'missing active VND queue')
    def delta(dev):
        return [b-a for a,b in zip(w[0][1][dev],w[-1][1][dev])]
    def stuck(dev):
        return any(all(r[2][dev][k]>0 for r in w) for k in w[0][2][dev])
    v,p=delta(vnd),delta(ipa)
    print('rx tx rxerr rxdrop txerr txdrop', vnd,v,ipa,p)
    for d in w[0][1]:
        if d in (vnd,ipa):continue
        if any(delta(d)) or any(any(r[2].get(d,{}).values()) for r in w):
            return 2,'MIXED_BEARERS'
        if d not in w[0][2]:
            up,qdisc=w[0][5][d]
            if up or qdisc not in ('noop','noqueue'):return 2,'MISSING_BEARER_QUEUE'
    if any(v[2:]+p[2:]):return 1,'LOCAL_DROP_OR_ERROR'
    if not v[1] and stuck(vnd):return 1,'TX_BACKLOG_UNATTRIBUTED'
    if v[1] and not p[1] and stuck(ipa):return 1,'KERNEL_IPA_TX_BACKLOG'
    if p[0]>=3 and not v[0]:return 2,'IPA_RX_WITHOUT_VND_RX'
    return 2,'INCONCLUSIVE'
def session(serial, folder, vnd):
    lease(serial, 660)
    folder.mkdir(mode=0o700)
    print("Start the cellular workload now. Keep the hotspot off.", flush=True)
    rc, msg = sim(serial, folder/'sim', vnd)
    print(msg, flush=True)
    if rc == 1:
        return rc, msg
    a = parse((folder/'sim'/'sim-before').read_text())
    b = parse((folder/'sim'/'sim-after').read_text())
    require(a['ap'] == b['ap'] == 0, 'hotspot active during SIM stage')
    require(a['build'] == b['build'] and a['release'] == b['release'], 'build changed')
    print("Enable hotspot manually, verify client traffic and turn screen off.", flush=True)
    try:
        input("Press Enter for standby. Wait for the unplug cue. ")
        rc, msg = run(serial, folder/'ap', 90)
        if rc != 1 and parse((folder/'ap'/'before').read_text(),standby=True)['boot'] != b['boot']:
            return 1, 'REBOOT between stages'
    finally:
        print("Check client traffic and restore prior hotspot state manually.", flush=True)
    if rc == 0:
        return 2, msg + '. SIM timing review still required'
    return rc, msg

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    sub=cli.add_subparsers(dest='mode',required=True)
    for name in ('session','sim','hotspot','review'):
        p=sub.add_parser(name)
        if name!='review':p.add_argument('serial',choices=sorted(LAB))
        p.add_argument('folder',type=Path)
        if name!='hotspot':p.add_argument('vnd')
        if name=='review':
            p.add_argument('start',type=float)
            p.add_argument('end',type=float)
    a=cli.parse_args()
    print('Limited coverage. No DFC events or modem attribution. AP and wake evidence at endpoints only.')
    try:
        if a.mode=='session':rc,msg=session(a.serial,a.folder,a.vnd)
        elif a.mode=='review':rc,msg=review_dir(a.folder,a.vnd,a.start,a.end)
        elif a.mode=='sim':rc,msg=sim(a.serial,a.folder,a.vnd)
        else:rc,msg=run(a.serial,a.folder,90)
    except (EOFError,ValueError,StopIteration,IndexError,OSError,subprocess.SubprocessError) as e:
        rc,msg=2,str(e) if isinstance(e,ValueError) else type(e).__name__
    print(['OBSERVED','FINDING','INCOMPLETE'][rc],msg)
    sys.exit(rc)
