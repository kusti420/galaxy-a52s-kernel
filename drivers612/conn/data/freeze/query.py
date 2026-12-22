"""Summarize observed DFC transactions. No inference of modem delivery."""
import sys
from collections import Counter
from errno import ECOMM, EMSGSIZE, ENODATA, ENOMEM, EPROTO, ESHUTDOWN
from pathlib import Path
from classify import parse


def summarize(text):
    records = []
    try:
        parse(text, records)
    except (StopIteration, IndexError) as error:
        raise ValueError('truncated') from error

    # Validate all outcomes before emitting any rows. dfc_qmap.c emits
    # ENOMEM before allocating a transaction ID. rmnet_qmap_send returns
    # only ECOMM or success for the control channel. A short response
    # cannot contain a complete linear header and bearer payload.
    for _, tx, _, bearer, result, rx in records:
        if rx:
            valid = (result in (0, -ENODATA, -EPROTO, -ESHUTDOWN)
                     or (result == -EMSGSIZE and bearer == -1))
        else:
            valid = result in (0, -ECOMM) or (result == -ENOMEM and tx == 0)
        if not valid:
            raise ValueError(f'impossible query result {result} for response={rx} tx_id={tx} bearer={bearer}')

    by_key = {}
    uses = Counter()
    unknown_bearer = set()
    for stamp, tx, mux, bearer, result, rx in records:
        key = (tx, mux, bearer)
        # QMAP allocates IDs globally and resets the counter on init.
        # Only the pre-allocation failure has a synthetic zero ID.
        if not rx and not (tx == 0 and result == -ENOMEM):
            uses[tx] += 1
        if rx and bearer < 0:
            unknown_bearer.add((tx, mux))
        if result and not rx:
            yield stamp, key, 'LOCAL_ERROR', result
            continue
        by_key.setdefault(key, [[], []])[rx].append((stamp, result))
    for key, (sent, received) in by_key.items():
        # A reply can race the post-send tracepoint. An earlier stamp
        # cannot distinguish that race from a stale transaction.
        if (not sent or uses[key[0]] > 1 or len(received) > 1 or key[:2] in unknown_bearer
                or (received and received[0][0] < sent[0][0])):
            # Preserve every response even when pairing is unsafe.
            for stamp, rc in received or sent:
                yield stamp, key, 'AMBIGUOUS_OR_UNMATCHED', rc
        elif not received:
            yield sent[0][0], key, 'OPEN_IN_CAPTURE', None
        else:
            rc = received[0][1]
            yield sent[0][0], key, 'REPLY_REJECTED' if rc else 'REPLY', rc


if __name__ == '__main__':
    try:
        for record in summarize(Path(sys.argv[1]).read_text()):
            print(*record)
    except (OSError, ValueError, IndexError, StopIteration) as error:
        sys.exit('INCOMPLETE '+(str(error) or 'truncated'))
