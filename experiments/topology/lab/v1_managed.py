"""Exercise a real Coolify Dockerfile resource through the current Mini ingress."""
import pair as p, time, subprocess
for stage in ["v1","v2","restart"]:
 code=(p.HERE/"resource.py").read_bytes()+f"\nrun({stage!r})\n".encode()
 proc=p.invoke("prod","sudo -n /usr/bin/python3 -IBu -",code,check=False,timeout=640)
 print(stage,proc.returncode,proc.stdout.decode()[:80])
 if proc.returncode: raise RuntimeError("API")
 expected=b"v1" if stage=="v1" else b"v2"
 for attempt in range(30):
  test=subprocess.run(["curl","-qfsS","--noproxy","*","--max-time","5","--cacert",p.HOME/"ingress-ca.pem","--connect-to","app.solo.test:443:127.0.0.1:28441","https://app.solo.test/p2/"],capture_output=True)
  if test.returncode==0 and test.stdout.strip()==expected:break
  time.sleep(2)
 else:raise RuntimeError("wrong managed response")
 print("PASS",stage,"through ingress")
 p.fixture("probe")
