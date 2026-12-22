"""python3 check-alloc.py /path/to/ipa_qmi_service.c (pycparser, no kernel build)."""
import re
import sys
from pathlib import Path
from pycparser import c_parser, c_ast as C

src = Path(sys.argv[1]).read_text()
start = src.index("static void ipa3_qmi_service_init_worker(struct work_struct *work)\n{")
src = re.sub(r"/\*.*?\*/", "", src[start:src.index("static DECLARE_WORK(", start)], flags=re.S)
body = c_parser.CParser().parse(src).ext[0].body.block_items
labels = {n.name: i for i, n in enumerate(body) if isinstance(n, C.Label)}
ctx, svc, wq, cl = "ipa3_qmi_ctx", "ipa3_svc_handle", "ipa_clnt_req_workqueue", "ipa_q6_clnt"

def run(apq, failure, expected):
    diagnostics = {
        ctx: "allocate ipa3_qmi_ctx", svc: "allocate ipa_a5 service handle",
        cl: "allocate Q6 client handle", wq: "clnt_req workqueue failed",
        "qmi_handle_init:"+svc: "Initializing ipa_a5 svc",
        "qmi_add_server:"+svc: "Registering ipa_a5 svc",
        "qmi_handle_init:"+cl: "Creating clnt handle",
        "qmi_add_lookup:"+cl: "Adding Q6 Svc",
    }
    stack = []
    live, ready, pointers = set(), set(), set()
    seen, logs = [], []
    def condition(n):
        if isinstance(n, C.UnaryOp) and n.op == "!":
            return not condition(n.expr)
        if isinstance(n, C.FuncCall) and n.name.name == "ipa3_is_apq":
            return apq
        if isinstance(n, C.ID) and n.name in (svc, cl, ctx, wq):
            return n.name in pointers
        if isinstance(n, C.BinaryOp) and n.op == "<" and n.left.name == "rc" and n.right.value == "0":
            return seen[-1] == failure
        raise ValueError(n)
    todo = list(body)
    for _ in range(100):
        if not todo:
            break
        n = todo.pop(0)
        if isinstance(n, C.Return):
            break
        if isinstance(n, C.Label):
            todo.insert(0, n.stmt)
        elif isinstance(n, C.Goto):
            todo = body[labels[n.name]:]
        elif isinstance(n, C.Compound):
            todo[:0] = n.block_items
        elif isinstance(n, C.If):
            arm = n.iftrue if condition(n.cond) else n.iffalse
            if arm:
                todo.insert(0, arm)
        elif isinstance(n, C.Decl):
            assert n.name == "rc"
        elif isinstance(n, C.Assignment):
            if isinstance(n.lvalue, C.StructRef):
                assert n.lvalue.name.name == ctx and ctx in live
                continue
            name, expr = n.lvalue.name, n.rvalue
            if isinstance(expr, C.ID) and expr.name == "NULL":
                pointers.discard(name)
            elif name == "rc":
                h = expr.args.exprs[0].name
                assert h in live
                op = expr.name.name + ":" + h
                seen.append(op)
                if expr.name.name == "qmi_handle_init":
                    if op != failure:
                        ready.add(h)
                else:
                    assert h in ready
            else:
                assert expr.name.name == ("create_singlethread_workqueue" if name == wq else "vzalloc")
                seen.append(name)
                if name != failure:
                    stack.append(name)
                    live.add(name)
                    pointers.add(name)
        elif isinstance(n, C.FuncCall):
            op, a = n.name.name, n.args.exprs
            if op == "IPAERR_BOOTUP":
                if failure in seen:
                    logs.append(a[0].value)
                    if ":" in failure:
                        assert "%d" in logs[-1] and a[1].name == "rc", "missing rc"
            elif op == "qmi_handle_release":
                ready.remove(a[0].name)
            elif op in ("destroy_workqueue", "vfree"):
                h = a[0].name
                if op == "vfree" and h not in pointers:
                    continue
                assert h not in ready and h in pointers and (h == wq) == (op == "destroy_workqueue")
                assert stack and stack.pop() == h, "out of order free"
                live.remove(h)
            elif op != "IPADBG_BOOTUP":
                raise ValueError(op)
        else:
            raise ValueError(n)
    else:
        raise RuntimeError("loop")
    if failure:
        assert logs and diagnostics[failure] in logs[0], (failure, logs)
        assert seen == expected[:expected.index(failure)+1]
        assert not (live or ready or pointers) and len(logs) == 1, (live, ready, pointers, logs)
    else:
        assert seen == expected and not logs
        assert live == pointers == ({ctx, cl, wq} if apq else {ctx, svc, cl, wq})
        assert ready == ({cl} if apq else {cl, svc})

if not __debug__:
    sys.exit("assertions required")
errors = 0
for apq in (False, True):
    steps = [ctx] + ([] if apq else [svc, "qmi_handle_init:"+svc, "qmi_add_server:"+svc])
    steps += [wq, cl, "qmi_handle_init:"+cl, "qmi_add_lookup:"+cl]
    for failure in steps + [None]:
        case = ("APQ" if apq else "MSM", failure or "success")
        try:
            run(apq, failure, steps)
        except AssertionError as e:
            errors += 1
            print("FAIL", *case, e)
        else:
            print("PASS", *case)
sys.exit(bool(errors))
