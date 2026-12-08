"""Visitors from away (the family's tailnet seats) can watch and ask for a print, and change nothing else."""
import ipaddress
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workshop  # noqa: E402

workshop.CFG.update(remote_from=[ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("192.168.1.102/32")],
                    trusted_proxies={"192.168.1.211"})

# who the visitor is: Caddy's last X-Forwarded-For hop when Caddy forwarded it, else the direct peer
assert workshop.client_ip("192.168.1.211", "100.101.1.2") == "100.101.1.2"
assert workshop.client_ip("192.168.1.211", "1.2.3.4, 192.168.1.102") == "192.168.1.102"   # only the last hop counts
assert workshop.client_ip("192.168.1.50", "100.101.1.2") == "192.168.1.50"   # an untrusted peer can't claim an address
assert workshop.client_ip("192.168.1.211", None) == "192.168.1.211"

assert workshop.is_away("100.101.1.2") and workshop.is_away("192.168.1.102")
assert not workshop.is_away("192.168.1.50") and not workshop.is_away("192.168.1.211") and not workshop.is_away("junk")

# from away: reading and asking only
ask = json.dumps({"what": "a hook", "qty": 1}).encode()
assert workshop.away_allows("GET", "/api/history?limit=3", None)
assert workshop.away_allows("POST", "/api/requests", ask)
for method, path, body in [("POST", "/api/requests", json.dumps({"id": 3, "state": "done"}).encode()),   # moving a request on
                           ("POST", "/api/requests", b"not json"),
                           ("POST", "/moonraker/printer/print/start?filename=x.gcode", None),
                           ("POST", "/moonraker/printer/print/pause", None),
                           ("POST", "/api/bed", b"{}"), ("POST", "/api/load", b"{}"), ("POST", "/api/lower-bed", b"{}"),
                           ("POST", "/api/slice", b"{}"), ("POST", "/mcp", b"{}"), ("DELETE", "/mcp", None),
                           ("POST", "/api/requests?x=1/../bed", b"{}")]:
    assert not workshop.away_allows(method, path, body), (method, path)

# the route refuses before anything else runs, and the page knows to say so
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "workshop.py"), encoding="utf-8").read()
assert 'self.away() and not away_allows(self.command, p, self.body())' in src
i_guard, i_allowed = src.index("and not away_allows(self.command, p, self.body())"), src.index('if not self.allowed():\n            return self.send(403')
assert i_allowed < i_guard < src.index('if urllib.parse.urlparse(p).path == "/mcp":\n            return self.mcp()')
assert '"away": self.away()' in src
print("ok")
