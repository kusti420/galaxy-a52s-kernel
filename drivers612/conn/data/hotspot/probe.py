"""Read-only, two endpoints. Lease first. Use an already active hotspot and screen off."""
import argparse,re,shlex,subprocess,sys,time
from pathlib import Path
H=Path.home()
sys.path.insert(0,str(H/'agents/hub'))
import lib
LAB={'PHONE2','PHONE1','DAILYPHONE'}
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
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('serial')
    p.add_argument('output',type=Path)
    p.add_argument('seconds',type=int,nargs='?',default=90)
    args=p.parse_args()
    try: rc,msg=run(args.serial,args.output,args.seconds)
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        rc,msg=2,str(e) if isinstance(e,ValueError) else type(e).__name__
    print(['OBSERVED','BUG','INCOMPLETE'][rc],msg)
    sys.exit(rc)
