import json, socket, sys, time
HOST, PORT, SECONDS = "127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 5002, 5
IDS = {"BASE", "STAGE", "FLOOR_1", "FLOOR_3"}
s = socket.create_connection((HOST, PORT), timeout=3); f = s.makefile("r", encoding="utf-8")
end, errors, meas, status, last_seq, last_t = time.time() + SECONDS, [], 0, 0, None, None
def err(m):
    errors.append(m)
while time.time() < end:
    line = f.readline()
    if not line: err("connection closed"); break
    if not line.endswith("\n"): err("line not newline-terminated")
    try: r = json.loads(line, parse_constant=lambda c: err(f"non-JSON constant {c}"))
    except ValueError as e: err(f"invalid JSON: {e}"); continue
    if r.get("type") == "status": status += 1; continue
    if r.get("type") != "measurement": continue
    cycles = r["samples"] if "samples" in r else [r]
    for c in cycles:
        meas += 1; seq, t = c.get("sequence"), c.get("t_ms")
        if not isinstance(seq, int) or not isinstance(t, (int, float)): err("missing sequence/t_ms"); continue
        if last_seq is not None and seq != last_seq + 1: err(f"sequence jump {last_seq}->{seq}")
        if last_t is not None and t <= last_t: err(f"t_ms not increasing {last_t}->{t}")
        last_seq, last_t = seq, t
        got = {x.get("id") for x in c.get("sensors", [])}
        if got != IDS: err(f"sensors {sorted(got)} != {sorted(IDS)}")
        for x in c.get("sensors", []):
            v, ok = x.get("ax_m_s2"), x.get("valid")
            if ok and not isinstance(v, (int, float)): err(f"{x.get('id')}: valid but value {v!r}")
            if not ok and v is not None: err(f"{x.get('id')}: invalid but value {v!r} (must be null)")
            if ok and abs(v) > 200: err(f"{x.get('id')}: {v} m/s2 - wrong unit?")
rate = meas / SECONDS
if status == 0: err("no status record received")
if rate < 100: err(f"rate {rate:.0f} Hz < 100 Hz")
print(f"{meas} cycles, {rate:.0f} Hz, {status} status records")
print("PASS" if not errors else "FAIL\n" + "\n".join(sorted(set(errors))[:20]))
