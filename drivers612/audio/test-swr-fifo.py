#!/usr/bin/env python3
"""Exercise the actual SoundWire FIFO commands and master callbacks on a host."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    Path(__file__).parent / "audio-kernel/soc/swr-mstr-ctrl.c")
text = source.read_text()


def body(name):
    start = re.search(r"^static [^\n]*\b" + name + r"\([^;]+?\n\{", text, re.M).start()
    return text[start:text.index("\n}", start) + 2]


driver = "\n".join(body(name) for name in (
    "is_swr_clk_needed", "swrm_core_vote_request", "swrm_ahb_read", "swrm_ahb_write",
    *(("swr_master_read_checked",) if "static int swr_master_read_checked(" in text else ()),
    "swr_master_read", "swr_master_write", "swrm_get_packed_reg_val",
    *(("swrm_fifo_ready",) if "swrm_fifo_ready(" in text else ()), "swrm_wait_for_fifo_avail", "swrm_cmd_fifo_rd_cmd",
    "swrm_cmd_fifo_wr_cmd", "swrm_read", "swrm_write", "swr_master_bulk_write", "swrm_bulk_write"))
stub = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
struct swr_master { int dev; };
struct swr_mstr_ctrl {
    u8 cmd_id, rcmd_id, wcmd_id, wr_fifo_depth;
    bool dev_up, req_clk_switch;
    int (*read)(void *, int);
    int (*write)(void *, int, int);
    int (*core_vote)(void *, bool);
    int clklock, version, swrm_dig_base;
    int iolock, devlock;
    void *handle;
    int (*bulk_write)(void *, u32 *, u32 *, size_t);
} ctrl;
static int pm, checks, failures, issued, reads, writes, broadcast, polls;
static u32 responses[4], last_request;
static int down_at, full_for, full_after, depth, empty_through, empty_after_first;
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL %d %s\n",__LINE__,#x); } } while (0)
#define SWR_REG_VAL_PACK(data,dev,id,reg) ((reg)|((id)<<16)|((dev)<<20)|((u32)(data)<<24))
#define SWR_BROADCAST_CMD_ID 15
#define SWRM_WR_CHECK_AVAIL 0
#define SWRM_RD_CHECK_AVAIL 1
#define SWRM_CMD_FIFO_CMD 5
#define kcalloc(n,w,g) calloc(n,w)
#define kfree(p) free(p)
#define READ_ONCE(x) (x)
#define mutex_lock(p) (++*(p))
#define mutex_unlock(p) do { --*(p); if ((p)==&ctrl.devlock && down_at && polls==down_at) ctrl.dev_up=false; } while(0)
#define dev_dbg(...)
#define dev_err(...)
#define dev_err_ratelimited(...)
#define pr_debug(...)
#define usleep_range(...)
#define swr_get_ctrl_data(m) (&ctrl)
#define swrm_runtime_resume(d) ((void)0)
#define pm_runtime_get_sync(d) (++pm)
#define pm_runtime_put_autosuspend(d) (--pm)
#define pm_runtime_mark_last_busy(d)
#define swrm_is_msm_variant(v) false
#define wait_for_completion_timeout(...) (++broadcast)
#define DEFINE_RATELIMIT_STATE(name,period,n) int name
#define __ratelimit(p) 1
#define SWRM_VERSION_1_5_1 151
#define TRUE true
#define FALSE false
#ifndef ENOTSYNC
#define ENOTSYNC 522
#endif
static int fail_at, err, attempts, refs, accesses;
static int vote(void *handle, bool enable) {
    if (!enable) {
        refs--;
        return 0;
    }
    int result=(++attempts==fail_at ? err : 0);
    if (!result || result==-ENOTSYNC) refs++;
    return result;
}
#define swrm_clk_request(s,enable) vote(s,enable)
static int reg_read(void *handle, int reg) {
    struct swr_mstr_ctrl *s=handle;
    accesses++;
    if (reg==1) {
        polls++;
        bool full=polls<=full_for || polls>full_after;
        bool ready=polls>empty_through && !(empty_after_first && reads && issued==1);
        return (ready<<16) | (full ? depth<<8 : 0);
    }
    CHECK(reg==2 && reads<4);
    return responses[reads++ % 4];
}
static int reg_write(void *handle, int reg, int value) {
    struct swr_mstr_ctrl *s=handle;
    accesses++;
    CHECK(s->iolock==1);
    if (reg==3) { issued++; last_request=value; }
    else if (reg==4) writes++;
    else CHECK(reg==5);
    return 0;
}
#define ioread32(reg) reg_read(&ctrl,reg)
#define iowrite32(v,reg) reg_write(&ctrl,reg,v)
"""
for name in ("MAX_FIFO_RD_FAIL_RETRY", "SWR_OVERFLOW_RETRY_COUNT"):
    stub += re.search(r"^#define " + name + r"\s+\d+", text, re.M).group() + "\n"
suffix = "(ee)" if "SWRM_CMD_FIFO_STATUS(" in driver else ""
for i, reg in enumerate(("STATUS", "RD_FIFO", "RD_CMD", "WR_CMD"), 1):
    stub += f"#define SWRM_CMD_FIFO_{reg}{suffix} {i}\n"
if "get_cmd_id(swrm)" in driver:
    stub += body("get_cmd_id") + "\n"

tests = r"""
static void reset(void) {
    ctrl=(struct swr_mstr_ctrl){.dev_up=true,.wr_fifo_depth=8,.rcmd_id=2};
    issued=reads=writes=broadcast=polls=0;
    ctrl.handle=&ctrl;
    ctrl.version=200;
    ctrl.core_vote=vote;
    attempts=refs=accesses=fail_at=err=0;
    down_at=full_for=empty_through=empty_after_first=0;
    depth=8;
    full_after=999;
    for(int i=0;i<4;i++) responses[i]=0x4ab;
}
static void balanced(void) {
    CHECK(pm==0 && !ctrl.iolock && !ctrl.devlock && !ctrl.clklock && !refs);
}
int main(void) {
    struct swr_master m={0};
    for(int platform=0;platform<2;platform++) {
        for(int match=0;match<=4;match++) {
            reset();
            ctrl.read=platform ? reg_read : NULL;
            if(match<4) responses[match]=0x312;
            u8 buf=0x75;
            int ret=swrm_read(&m,1,7,&buf,1);
            CHECK(ret==(match==4 ? -EIO : 0));
            CHECK(buf==(match==4 ? 0x75 : 0x12));
            CHECK(issued==(match>=3 ? 2 : 1));
            CHECK(reads==(match==4 ? 4 : match+1));
            CHECK(ctrl.rcmd_id==3 && ((last_request>>16)&15)==3);
            balanced();
        }
    }
    reset();
    int data=0x1234;
    CHECK(swrm_cmd_fifo_rd_cmd(&ctrl,&data,1,0,7,1)==-EIO);
    CHECK(data==0x1234);
    balanced();
    for(int id=0;id<=14;id++) {
        reset();
        ctrl.rcmd_id=id;
        int next=(id+1)%15;
        responses[0]=(next<<8)|0x65;
        u8 buf=0;
        CHECK(swrm_read(&m,1,7,&buf,1)==0);
        CHECK(buf==0x65 && ctrl.rcmd_id==next && issued==1 && reads==1);
        balanced();
    }
    u8 values[]={1,2,3};
    u16 regs[]={7,8,9};
    for(int busy=0;busy<=31;busy++) {
        reset();
        full_for=busy;
        CHECK(swrm_write(&m,1,7,values)==(busy==31 ? -ETIMEDOUT : 0));
        CHECK(writes==(busy<31) && polls==(busy==31 ? 31 : busy+1));
        balanced();
    }
    for(int busy=0;busy<=31;busy++) {
        reset();
        full_for=busy;
        CHECK(swrm_cmd_fifo_wr_cmd(&ctrl,1,15,15,7)==(busy==31 ? -ETIMEDOUT : 0));
        CHECK(broadcast==(busy<31) && writes==(busy<31));
        balanced();
    }
    reset();
    down_at=2;
    full_for=31;
    CHECK(swrm_write(&m,1,7,values)==-ENODEV);
    CHECK(!writes && polls==2);
    balanced();
    reset();
    u32 control=5, arg=1;
    full_for=31;
    CHECK(!swr_master_bulk_write(&ctrl,&control,&arg,1) && !polls);
    balanced();
    reset();
    depth=9;
    full_for=31;
    CHECK(swrm_write(&m,1,7,values)==-ETIMEDOUT && !writes);
    balanced();
    for(int i=0;i<=3;i++) {
        reset();
        full_after=i;
        CHECK(swrm_bulk_write(&m,1,regs,values,3)==(i==3 ? 0 : -ETIMEDOUT));
        CHECK(writes==i);
        balanced();
    }
    for(int platform=0;platform<2;platform++) {
        reset();
        ctrl.read=platform ? reg_read : NULL;
        full_for=31;
        u8 buf=0x75;
        CHECK(swrm_read(&m,1,7,&buf,1)==-ETIMEDOUT);
        CHECK(!issued && !reads && buf==0x75);
        balanced();
        reset();
        ctrl.read=platform ? reg_read : NULL;
        ctrl.rcmd_id=14;
        responses[0]=0;
        empty_through=32;
        CHECK(swrm_read(&m,1,7,&buf,1)==-ETIMEDOUT);
        CHECK(issued==1 && !reads && buf==0x75);
        balanced();
        reset();
        ctrl.read=platform ? reg_read : NULL;
        responses[0]=0x312;
        empty_through=31;
        CHECK(!swrm_read(&m,1,7,&buf,1));
        CHECK(issued==1 && reads==1 && buf==0x12);
        balanced();
        reset();
        ctrl.read=platform ? reg_read : NULL;
        full_after=2;
        CHECK(swrm_read(&m,1,7,&buf,1)==-ETIMEDOUT);
        CHECK(issued==1 && reads==3 && buf==0x12);
        balanced();
        reset();
        ctrl.read=platform ? reg_read : NULL;
        empty_after_first=1;
        responses[1]=0x365;
        CHECK(!swrm_read(&m,1,7,&buf,1));
        CHECK(issued==2 && reads==2 && buf==0x65);
        balanced();
    }
    reset();
    ctrl.write=reg_write;
    ctrl.read=reg_read;
    CHECK(!swrm_write(&m,1,7,values) && writes==1 && !attempts);
    balanced();
    /* Three mismatches and a matching reissue, including the 5.4 FIFO flush. */
    reset();
    responses[3]=0x312;
    u8 retry_value=0;
    CHECK(!swrm_read(&m,1,7,&retry_value,1) && retry_value==0x12);
    int length=attempts;
    for(int stage=1;stage<=length;stage++) {
        reset();
        responses[3]=0x312;
        fail_at=stage;
        err=-ENOTSYNC;
        retry_value=0x75;
        CHECK(swrm_read(&m,1,7,&retry_value,1)==-ENOTSYNC);
        CHECK(retry_value==0x75 && accesses==stage-1 && attempts==stage);
        balanced();
    }
    for(int stage=1;stage<=2;stage++) {
        reset();
        fail_at=stage;
        err=-ENOTSYNC;
        CHECK(swrm_cmd_fifo_wr_cmd(&ctrl,1,15,15,7)==-ENOTSYNC);
        CHECK(!writes && !broadcast);
        balanced();
    }
    for(int mode=0;mode<3;mode++) {
        int failure=mode==0 ? -ENOTSYNC : -EIO;
        for(int op=0;op<2;op++) {
            reset();
            if(mode==2) ctrl.version=151;
            fail_at=1;
            err=failure;
            u32 val=0x456;
            int rc=op ? swrm_ahb_write(&ctrl,4,&val) : swrm_ahb_read(&ctrl,2,&val);
            CHECK(rc==failure && !accesses && val==0x456);
            balanced();
        }
        for(int stage=1;stage<=4;stage++) {
            reset();
            if(mode==2) ctrl.version=151;
            ctrl.rcmd_id=14;
            responses[0]=0x42;
            fail_at=stage;
            err=failure;
            u8 buf=0x91;
            CHECK(swrm_read(&m,1,7,&buf,1)==failure);
            CHECK(buf==0x91 && accesses==stage-1);
            balanced();
            responses[reads]=(u32)((ctrl.rcmd_id+1)%15)<<8 | 0x31;
            CHECK(!swrm_read(&m,1,7,&buf,1) && buf==0x31);
            balanced();
            reset();
            if(mode==2) ctrl.version=151;
            fail_at=stage;
            err=failure;
            CHECK(swrm_bulk_write(&m,1,regs,values,3)==failure);
            CHECK(accesses==stage-1 && writes==(stage-1)/2);
            balanced();
            if(stage>2) continue;
            reset();
            if(mode==2) ctrl.version=151;
            fail_at=stage;
            err=failure;
            CHECK(swrm_write(&m,1,7,values)==failure);
            CHECK(accesses==stage-1 && !writes);
            balanced();
            CHECK(!swrm_write(&m,1,7,values) && writes==1);
            balanced();
        }
    }
    reset();
    ctrl.dev_up=false;
    u32 val=0xab;
    CHECK(swrm_ahb_read(&ctrl,2,&val)==-ENODEV && val==0xab);
    CHECK(swrm_ahb_write(&ctrl,4,&val)==-ENODEV && !accesses);
    balanced();
    printf("%d checks, %d failures\n",checks,failures);
    return failures!=0;
}
"""
with tempfile.TemporaryDirectory() as work:
    exe = Path(work) / "check"
    subprocess.run(["cc", "-Werror", "-std=gnu11", "-x", "c", "-", "-o", exe],
                   input=stub + driver + tests, text=True, check=True)
    sys.exit(subprocess.run([exe]).returncode)
