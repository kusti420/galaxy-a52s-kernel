#!/usr/bin/env python3
"""Read an Android telephony metrics snapshot on stdin and emit aggregate counts."""
import sys
import subprocess
from pathlib import Path
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

schema_dir = Path.home() / "git/android/frameworks/opt/telephony/proto/src"
descriptor = subprocess.check_output(
    ["protoc", "--descriptor_set_out=/dev/stdout", "persist_atoms.proto"], cwd=schema_dir
)
pool = descriptor_pool.DescriptorPool()
for file_descriptor in descriptor_pb2.FileDescriptorSet.FromString(descriptor).file:
    pool.Add(file_descriptor)
atoms_class = message_factory.GetMessageClass(
    pool.FindMessageTypeByName("telephonyStatsLog.PersistAtoms")
)
atoms = atoms_class.FromString(sys.stdin.buffer.read())
if not atoms.build_fingerprint or atoms.build_fingerprint != sys.argv[1]:
    sys.exit("Telephony snapshot has no matching build fingerprint")

sessions = atoms.voice_call_session
connected = [c for c in sessions if not c.setup_failed and c.rat_at_connected == 13
             and c.bearer_at_start == 2 and not c.is_iwlan_cross_sim_at_connected]
stayed = [c for c in connected if c.bearer_at_end == 2 and c.rat_at_end == 13
          and c.rat_switch_count_after_connected == 0 and not c.srvcc_completed
          and not c.is_iwlan_cross_sim_at_end]
print(f"retained_sessions={len(sessions)}")
print(f"ims_connected_lte={len(connected)}")
print(f"ims_ended_lte_without_observed_switch={len(stayed)}")
# The Samsung framework clears the retained session array on a successful pull.
if atoms.HasField("voice_call_session_pull_timestamp_millis"):
    print(f"session_window_start_ms={atoms.voice_call_session_pull_timestamp_millis}")
print(f"ims_start_lte_setup_failed={sum(c.bearer_at_start == 2 and c.rat_at_start == 13 and c.setup_failed for c in sessions)}")
print(f"ims_lte_connected_then_srvcc={sum(c.srvcc_completed for c in connected)}")
