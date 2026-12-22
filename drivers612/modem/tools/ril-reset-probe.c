// SPDX-License-Identifier: GPL-2.0-only
/*
 * Lab only. Issues the modem restart request exactly as libsec-ril's fallback does:
 * ioctl 0x8024c800 on an AF_QIPCRTR datagram socket with a 36 byte request, as uid 1001
 * holding CAP_NET_ADMIN. Runs in the caller's SELinux domain, not in rild's.
 *
 *   reset COUNT GAP_MS ID   COUNT requests from separate processes, GAP_MS apart
 *   refused                 the same request as uid 2000 without capabilities: expects EPERM
 *   lookup                  lists the QMI services the modem (node 0) offers right now
 */
#include <errno.h>
#include <linux/capability.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define AF_QRTR 42
struct request { char name[16]; char reason[16]; int32_t id; };
#define RESET _IOR(0xc8, 0, struct request)
_Static_assert(sizeof(struct request) == 36 && RESET == 0x8024c800, "Samsung ABI");
struct addr { uint16_t family, pad; uint32_t node, port; };
struct ctrl { uint32_t cmd, service, instance, node, port; };

static double now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_BOOTTIME, &t);
	return t.tv_sec + t.tv_nsec / 1e9;
}

static int become(int uid, int keep)
{
	struct __user_cap_header_struct h = { _LINUX_CAPABILITY_VERSION_3, 0 };
	struct __user_cap_data_struct d[2] = {};

	if (prctl(PR_SET_KEEPCAPS, keep) || syscall(SYS_setresgid, uid, uid, uid) ||
	    syscall(SYS_setresuid, uid, uid, uid))
		return -1;
	if (keep)
		d[0].effective = d[0].permitted = 1U << CAP_NET_ADMIN;
	return syscall(SYS_capset, &h, d);
}

static int reset(int uid, int keep, int id)
{
	struct request r = { "modem", "lab probe", id };
	int s, ret, err;
	double t;

	if (become(uid, keep)) {
		perror("credentials");
		return 2;
	}
	s = socket(AF_QRTR, SOCK_DGRAM, 0);
	if (s < 0) {
		perror("socket");
		return 2;
	}
	t = now();
	ret = ioctl(s, RESET, &r);
	err = ret < 0 ? errno : 0;
	printf("REQUEST start=%.3f ms=%.1f ret=%d errno=%d\n", t, (now() - t) * 1000, ret, err);
	fflush(stdout);
	return err == 0 ? 0 : err == EPERM ? 3 : 1;
}

static int lookup(void)
{
	struct ctrl c = { .cmd = 10 };	/* QRTR_TYPE_NEW_LOOKUP, any service */
	struct addr a;
	socklen_t len = sizeof(a);
	struct pollfd p = { .events = POLLIN };
	int found = 0;

	p.fd = socket(AF_QRTR, SOCK_DGRAM, 0);
	if (p.fd < 0 || getsockname(p.fd, (void *)&a, &len))
		return 2;
	a.port = 0xfffffffeU;	/* QRTR_PORT_CTRL */
	if (sendto(p.fd, &c, sizeof(c), 0, (void *)&a, sizeof(a)) != sizeof(c))
		return 2;
	while (poll(&p, 1, 1500) == 1) {
		if (recv(p.fd, &c, sizeof(c), 0) < (int)sizeof(c))
			continue;
		if (c.cmd != 4)		/* QRTR_TYPE_NEW_SERVER */
			continue;
		if (!c.service && !c.node && !c.port)
			break;		/* end of the initial list */
		if (c.node == 0) {
			printf("SERVICE %u\n", c.service);
			found++;
		}
	}
	printf("SERVICES %d\n", found);
	return 0;
}

int main(int argc, char **argv)
{
	int bad = 0, st;

	if (argc == 2 && !strcmp(argv[1], "lookup"))
		return lookup();
	if (argc == 2 && !strcmp(argv[1], "refused"))
		return reset(2000, 0, 1);
	if (argc != 5 || strcmp(argv[1], "reset") || atoi(argv[2]) < 1 || atoi(argv[2]) > 4)
		return 64;
	for (int i = 0; i < atoi(argv[2]); i++) {
		if (i && atoi(argv[3]))
			usleep(atoi(argv[3]) * 1000);
		if (!fork())
			_exit(reset(1001, 1, atoi(argv[4])));
	}
	while (wait(&st) > 0)
		bad |= !WIFEXITED(st) || WEXITSTATUS(st);
	return bad;
}
