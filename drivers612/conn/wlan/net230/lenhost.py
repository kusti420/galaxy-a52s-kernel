"""Shared by the test-*-lengths.py tests: cut real functions out of the driver, build them with stubs and AddressSanitizer.
Every case runs in its own process, so one bad access is one RED line and not the end of the test."""
import re, subprocess as sp, sys, tempfile
from pathlib import Path


def fn(path, *names):
    s = Path(path).read_text(); out = []
    for n in names:
        for m in re.finditer(r'(?m)^(?:[^\s#/*][^\n;=]*[ *])?' + n + r'\(', s):
            brace, semi = s.find('\n{', m.start()), s.find(';', m.start())
            if brace > 0 and (semi < 0 or brace < semi): break
        else: sys.exit(f'{n} not found in {path}')
        a = m.start()
        if s.startswith(n, a): a = s.rindex('\n', 0, a - 1) + 1
        out.append(s[a:s.index('\n}\n', brace) + 3])
    return '\n'.join(out)


def struct(path, name):
    return re.search(r'^struct ' + name + r' \{.*?^\}[^;]*;', Path(path).read_text(), re.S | re.M)[0] + '\n'


def cut(text, a, b):
    i = text.index(a); return text[i:text.index(b, i)]


PRE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stddef.h>
#include <unistd.h>
#include <sys/wait.h>
typedef int QDF_STATUS;
enum { QDF_STATUS_SUCCESS, QDF_STATUS_E_INVAL, QDF_STATUS_E_FAILURE, QDF_STATUS_E_NOMEM, QDF_STATUS_E_NULL_VALUE, QDF_STATUS_E_BUSY };
#define QDF_IS_STATUS_ERROR(s) ((s) != QDF_STATUS_SUCCESS)
#define QDF_IS_STATUS_SUCCESS(s) ((s) == QDF_STATUS_SUCCESS)
#define QDF_MIN(a, b) ((a) < (b) ? (a) : (b))
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define QDF_MAC_ADDR_SIZE 6
#define qdf_packed __attribute__((packed))
#define qdf_mem_copy memcpy
#define qdf_mem_cmp memcmp
#define qdf_mem_zero(p, n) memset(p, 0, n)
static int fail_malloc, frees;
static void *qdf_mem_malloc(size_t n) { return fail_malloc ? NULL : calloc(1, n); }
static void qdf_mem_free(void *p) { frees++; free(p); }
#define NOLOG(...) do { } while (0)
static int bad;
#define CHECK(x) do { if (!(x)) { printf("   line %d: %s\n", __LINE__, #x); fflush(stdout); _exit(3); } } while (0)
#define T(name, ...) do { fflush(stdout); pid_t p = fork(); int st; \
    if (!p) { if (!freopen("/dev/null", "w", stderr)) _exit(9); { __VA_ARGS__ } fflush(stdout); _exit(0); } \
    waitpid(p, &st, 0); bad += !!st; printf("%s %s\n", st ? "RED" : "ok ", name); } while (0)
/* a heap copy with nothing behind it */
static uint8_t *box(const void *s, size_t n) { uint8_t *p = malloc(n); memcpy(p, s, n); return p; }
static unsigned touch(const void *p, size_t n) { const volatile uint8_t *b = p; unsigned s = 0; while (n--) s += *b++; return s; }
'''


def run(body):
    with tempfile.TemporaryDirectory() as t:
        Path(t, 't.c').write_text(PRE + body)
        sp.run(['clang', '-g', '-O1', '-w', '-Werror=implicit-function-declaration', '-fsanitize=address', '-fno-omit-frame-pointer', '-o', t + '/t', t + '/t.c'], check=True)
        sys.exit(sp.run([t + '/t'], env={'ASAN_OPTIONS': 'detect_leaks=0'}).returncode)
