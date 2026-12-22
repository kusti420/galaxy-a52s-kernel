#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Replay detach, reconnect and policy completion in the SM5714 Type-C setters."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
sm = root / 'src/usb/typec/sm/sm5714'
src = Path(sys.argv[1]) if len(sys.argv) > 1 else sm / 'sm5714_typec.c'
text = src.read_text()


def section(begin, end, offset=0):
    start = text.index(begin, offset)
    return text[start:text.index(end, start)]


setters = section('#elif defined(CONFIG_TYPEC)\n', 'static const struct typec_operations',
                  text.rindex('#elif defined(CONFIG_TYPEC)', 0, text.index('static int sm5714_dr_set(')))
setters = setters.split('\n', 1)[1].rsplit('#if defined(CONFIG_SUPPORT_USB_TYPEC_OPS)', 1)[0]
detach = section('if (pdic_data->partner) {', '\n#endif',
                 text.index('static void sm5714_usbpd_notify_detach(void *data)\n{'))
delayed = section('#elif defined(CONFIG_TYPEC)', '\n#endif',
                  text.index('static void sm5714_role_swap_check(struct work_struct *wk)\n{'))
delayed = delayed.split('\n', 1)[1]
attach = section('if (usbpd_data->typec_try_state_change', '\n\t\t} else {',
                 text.index('if (usbpd_data->partner == NULL)'))

# Drive both directions through the policy's real PD completion blocks.
policy_src = Path(sys.argv[2]) if len(sys.argv) > 2 else sm / 'sm5714_policy.c'
policy = policy_src.read_text()
producers = re.findall(r'if \(pdic_data->typec_try_state_change == TRY_ROLE_SWAP_(?:DR|PR) &&'
                       r'.*?complete\(&pdic_data->typec_reverse_completion\);\s*}', policy, re.S)
if len(producers) != 4 or any('TRY_ROLE_SWAP_DR' not in block for block in producers[:2]):
    raise SystemExit('Unexpected SM5714 policy completion producers')
if 'TYPEC_SINK' not in producers[2] or 'TYPEC_SOURCE' not in producers[3]:
    raise SystemExit('Unexpected power role directions')

start = policy.index('static policy_state sm5714_usbpd_policy_prs_snk_src_source_on(')
source_on = policy[start:policy.index('\n}', start) + 2]

stub = r"""
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#define CONFIG_SUPPORT_USB_TYPEC_OPS 1
#define IS_ENABLED(config) 0
#define KERNEL_VERSION(a,b,c) 1
#define LINUX_VERSION_CODE 1
#define dev_info(...) ((void)0)
#define typec_set_pwr_role(...) ((void)0)
#define pr_info(...) ((void)0)
#define pr_err(...) ((void)0)
#define READ_ONCE(v) (v)
#define WRITE_ONCE(v,n) ((v) = (n))
#define cmpxchg(p,a,b) __sync_val_compare_and_swap(p,a,b)
#define IS_ERR(v) ((intptr_t)(v) < 0)
#define IS_ERR_OR_NULL(v) (!(v) || IS_ERR(v))
#define mutex_lock(p) do { if ((*(p))++) abort(); } while (0)
#define mutex_unlock(p) do { if (--(*(p))) abort(); } while (0)
#define typec_unregister_partner(p) ((void)0)
#define typec_get_drvdata(p) (&state)
#define reinit_completion(p) (*(p) = 0)
#define complete(p) (++(*(p)))
#define msecs_to_jiffies(t) 1
#define schedule_delayed_work(p,t) (scheduled++)
enum typec_data_role {TYPEC_DEVICE, TYPEC_HOST};
enum typec_role {TYPEC_SINK, TYPEC_SOURCE};
enum typec_port_type {TYPEC_PORT_SRC, TYPEC_PORT_SNK, TYPEC_PORT_DRP};
enum {TRY_ROLE_SWAP_NONE, TRY_ROLE_SWAP_PR, TRY_ROLE_SWAP_DR, TRY_ROLE_SWAP_TYPE};
enum {TYPE_C_ATTACH_SRC, TYPE_C_ATTACH_SNK, TYPE_C_ATTACH_DFP, TYPE_C_ATTACH_UFP,
      TYPE_C_ATTACH_DRP, TYPEC_PWR_MODE_USB, USB_STATUS_NOTIFY_DETACH};
struct typec_port {};
struct sm5714_phydrv_data {
    int typec_data_role, typec_power_role, typec_try_state_change;
    int pd_support, typec_reverse_completion, is_attached, pwr_opmode, _mutex;
    unsigned int typec_detach_seq;
    void *partner;
};
static struct sm5714_phydrv_data state;
enum {OK, LOST, REPLACED, WRONG, TIMEOUT, INTERMEDIATE, OLD_WORK, NO_PARTNER,
      BAD_PARTNER, SAME, INVALID, LOST_AFTER_OK, BEFORE_ARM,
      TX_PENDING, TX_FAILED, TX_OK, TX_CANCEL, CASES};
static int scenario, requested, kind, dispatched, scheduled, woke;
static void sm5714_data_role_change(struct sm5714_phydrv_data *d, int role)
{
    if (kind != TRY_ROLE_SWAP_DR || role != (requested ? TYPE_C_ATTACH_DFP : TYPE_C_ATTACH_UFP))
        abort();
    dispatched++;
}
static void sm5714_power_role_change(struct sm5714_phydrv_data *d, int role)
{
    if (kind != TRY_ROLE_SWAP_PR || role != (requested ? TYPE_C_ATTACH_SRC : TYPE_C_ATTACH_SNK))
        abort();
    dispatched++;
}
static void sm5714_rprd_mode_change(struct sm5714_phydrv_data *d, int role)
{
    dispatched++;
}
static void disconnect_peer(struct sm5714_phydrv_data *pdic_data)
{
    mutex_lock(&pdic_data->_mutex);
    pdic_data->is_attached = 0;
""" + detach + r"""
    mutex_unlock(&pdic_data->_mutex);
}
static void run_delayed(struct sm5714_phydrv_data *usbpd_data)
{
""" + delayed + r"""
}
static void policy_response(struct sm5714_phydrv_data *pdic_data, int role)
{
    if (kind == TRY_ROLE_SWAP_DR) {
        pdic_data->typec_data_role = role;
        if (role == TYPEC_DEVICE) {
""" + producers[0] + r"""
        } else {
""" + producers[1] + r"""
        }
    } else if (role == TYPEC_SINK) {
""" + producers[2] + r"""
    } else {
""" + producers[3] + r"""
    }
}
/* Run the entire source-on policy step, including the later IRQ result. */
#define CONFIG_TYPEC 1
#define msleep(t) ((void)0)
#define sm5714_cc_state_hold_on_off(...) ((void)0)
#define sm5714_usbpd_turn_on_source(...) ((void)0)
#define sm5714_usbpd_send_ctrl_msg(...) (pd.protocol_tx.status = DEFAULT_PROTOCOL_NONE)
#define policy_to_usbpd(p) (&pd)
typedef int policy_state;
enum {DEFAULT_PROTOCOL_NONE, TRANSMISSION_ERROR, MESSAGE_SENT};
enum {PE_PRS_SNK_SRC_Source_on = 1, PE_SRC_Startup, Error_Recovery};
struct sm5714_policy_data { int last_state, state; };
static struct sm5714_usbpd_data {
    struct sm5714_phydrv_data *phy_driver_data;
    struct { int status; } protocol_tx;
} pd = { .phy_driver_data = &state };
""" + source_on + r"""
static void source_transition(void)
{
    struct sm5714_policy_data p = {.state = PE_PRS_SNK_SRC_Source_on};
    /* Assert_Rp already set the local role before PS_RDY. */
    state.typec_power_role = TYPEC_SOURCE;
    pd.protocol_tx.status = MESSAGE_SENT;
    if (sm5714_usbpd_policy_prs_snk_src_source_on(&p) != p.state ||
        pd.protocol_tx.status != DEFAULT_PROTOCOL_NONE)
        abort();
    p.last_state = p.state;
    if (scenario == TX_CANCEL)
        disconnect_peer(&state);
    pd.protocol_tx.status = scenario == TX_PENDING ? DEFAULT_PROTOCOL_NONE :
                            scenario == TX_FAILED ? TRANSMISSION_ERROR : MESSAGE_SENT;
    int next = sm5714_usbpd_policy_prs_snk_src_source_on(&p);
    if (state.typec_reverse_completion > 1 ||
        next != (scenario == TX_PENDING ? p.state :
                 scenario == TX_FAILED ? Error_Recovery : PE_SRC_Startup))
        abort();
}
static int wait_for_completion_timeout(int *done, int timeout)
{
    struct sm5714_phydrv_data *usbpd_data = &state;
    int *role = kind == TRY_ROLE_SWAP_DR ? &state.typec_data_role : &state.typec_power_role;
    if (state._mutex || *done || state.typec_try_state_change != kind) abort();
    if (scenario == OLD_WORK)
        run_delayed(&state);
    if (scenario == OK || scenario == WRONG || scenario == INTERMEDIATE ||
        scenario == LOST_AFTER_OK || scenario == OLD_WORK) {
        if (scenario == INTERMEDIATE)
            *role = requested;
        else
            policy_response(&state, scenario == WRONG ? !requested : requested);
    }
    if (scenario == LOST || scenario == REPLACED || scenario == LOST_AFTER_OK)
        disconnect_peer(&state);
    if (scenario == REPLACED) {
        int event = 42;
        /* Same address and same role as requested, but a different connection. */
        state.partner = &state;
        state.is_attached = 1;
        *role = requested;
""" + attach + r"""
    }
    if (scenario >= TX_PENDING)
        source_transition();
    woke = *done != 0;
    return woke;
}
"""

# Simulate losing the connection while blocked on the threaded IRQ mutex.
stub += r"""
static int before_arm;
static void take_lock(int *lock)
{
    if (before_arm) {
        before_arm = 0;
        disconnect_peer(&state);
        state.partner = &state;
        state.is_attached = 1;
        state.typec_data_role = state.typec_power_role = !requested;
    }
    mutex_lock(lock);
}
#undef mutex_lock
#define mutex_lock(p) take_lock(p)
"""

cases = r"""
int main(void)
{
    int failures = 0, checks = 0;
    for (kind = TRY_ROLE_SWAP_PR; kind <= TRY_ROLE_SWAP_TYPE; kind++) {
        for (requested = 0; requested <= 1; requested++) {
            for (scenario = 0; scenario < CASES; scenario++) {
                if (kind == TRY_ROLE_SWAP_TYPE && scenario != REPLACED) continue;
                if (scenario >= TX_PENDING && (kind != TRY_ROLE_SWAP_PR || !requested)) continue;
                state = (struct sm5714_phydrv_data) {
                    .pd_support = 1, .is_attached = 1, .partner = &state,
                    .typec_data_role = !requested, .typec_power_role = !requested,
                    .typec_reverse_completion = 1
                };
                dispatched = scheduled = woke = 0;
                before_arm = scenario == BEFORE_ARM;
                int expected = 0, sends = 1, wake = 1, target = requested;
                switch (scenario) {
                case REPLACED:
                    if (kind == TRY_ROLE_SWAP_TYPE) break;
                    expected = -ENOTCONN;
                    break;
                case LOST: case LOST_AFTER_OK: case TX_CANCEL: expected = -ENOTCONN; break;
                case WRONG: expected = -EPROTO; break;
                case TX_PENDING: case TX_FAILED:
                case TIMEOUT: case INTERMEDIATE: expected = -ETIMEDOUT; wake = 0; break;
                case BEFORE_ARM: expected = -ENOTCONN; sends = wake = 0; break;
                case NO_PARTNER: case BAD_PARTNER:
                    state.partner = scenario == NO_PARTNER ? NULL : (void *)(intptr_t)-EIO;
                    expected = -ENOTCONN; sends = wake = 0;
                    break;
                case SAME: target = !requested; expected = -EPERM; sends = wake = 0; break;
                case INVALID: target = 9; expected = -EIO; sends = wake = 0; break;
                }
                int result = kind == TRY_ROLE_SWAP_DR ? sm5714_dr_set(NULL, target) :
                             kind == TRY_ROLE_SWAP_PR ? sm5714_pr_set(NULL, target) :
                             sm5714_port_type_set(NULL, target);
                if (scheduled)
                    run_delayed(&state);
                checks++;
                if (result != expected || dispatched != sends || woke != wake || state._mutex ||
                    scheduled != (kind == TRY_ROLE_SWAP_TYPE) ||
                    state.typec_try_state_change) {
                    fprintf(stderr, "FAIL kind=%d target=%d case=%d result=%d expected=%d sends=%d woke=%d\n",
                            kind, target, scenario, result, expected, dispatched, woke);
                    failures++;
                }
            }
        }
    }
    printf("SM5714 swap checks=%d failures=%d\n", checks, failures);
    return failures != 0;
}
"""

with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'roles'
    subprocess.run(['cc', '-std=gnu11', '-Werror', '-x', 'c', '-', '-o', exe],
                   input=stub + setters + cases, text=True, check=True)
    sys.exit(subprocess.run([exe], timeout=10).returncode)
