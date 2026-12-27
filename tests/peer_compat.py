"""Prove bi-directional compatibility with the current Pulse network on loopback only."""
import socket,subprocess,sys,tempfile,time
from pathlib import Path
import mesh
from linux_docker import Container
from test_mesh import metrics,wait_for

def trial(exe):
    with tempfile.TemporaryDirectory() as directory:
        base=Path(directory)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        a=mesh.Mesh(base/'a.json',port)
        c=mesh.Mesh(base/'c.json',port)
        args=[str(exe),str(base/'Lite'),str(port)]
        def start():
            return subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                    text=True,encoding='utf-8',creationflags=subprocess.CREATE_NO_WINDOW)
        def ask(code):
            p.stdin.write(code+'\n')
            p.stdin.flush()
            line=p.stdout.readline()
            assert line,('native process exited',p.poll())
            return line.strip()
        def loads(node):
            return {v['name']:v['data']['cpu']['load'] for v in node.overview() if v['status']=='Live'}
        def finish():
            if p.poll() is None:
                p.stdin.write('quit\n')
                p.stdin.flush()
                assert p.wait(timeout=5)==0
        p=start()
        try:
            a.connect("Atlas","127.0.0.1")
            a.publish(metrics(30),5)
            invite=ask(a.invite())
            assert invite.startswith('127.0.0.2 ')
            c.publish(metrics(61),5)
            c.connect("Cove","127.0.0.3",invite)
            wait_for(lambda:loads(a)=={'Lite':55,'Cove':61} and loads(c)=={'Lite':55,'Atlas':30})
            assert ask('state')=='active closed'
            saved=base/'Lite'/'command-center.bin'
            private=saved.read_bytes()
            assert b'127.0.0.' not in private and b'"members"' not in private and b'Atlas' not in private
            result=ask('view')
            assert 'Atlas=30-Live' in result and 'Cove=61-Live' in result,result
            print('PASS simultaneous full and compact peers, invitation in both directions',flush=True)
            assert ask('docker')==''
            c.share_docker(True)
            c.publish_docker([Container('a'*64,'cache','running','Up (healthy)','redis:7',
                                        ('11%','32MiB','4MB','2MB'),space='930MB')])
            wait_for(lambda:ask('docker')=='Cove=cache/Up (healthy)/11%/32MiB/4MB/2MB/930MB/redis:7')
            assert 'cache' not in str(a.overview()) and b'redis:7' not in saved.read_bytes()
            assert ask('alerts')==''
            c.publish_docker([Container('a'*64,'cache','running','Up (unhealthy)','redis:7')])
            wait_for(lambda:'Cove   ·   Unhealthy   ·   cache' in ask('alerts'))
            c.publish_docker([Container('a'*64,'cache','exited','Exited (1)','redis:7')])
            wait_for(lambda:'Cove   ·   Stopped   ·   cache' in ask('alerts'))
            assert ask('alerts').count('cache')==2
            c.publish(metrics(61),5)
            ask('running')
            wait_for(lambda:c.docker_baselines.get(next(p['id'] for p in c.overview() if p['name']=='Lite')))
            ask('exited')
            wait_for(lambda:any('Lite   ·   Stopped   ·   worker' in line for line in c.docker_alerts()))
            print('PASS cross-platform stopped and unhealthy notifications in both directions',flush=True)
            c.publish_docker(None)
            wait_for(lambda:ask('docker')=='Cove=unavailable')
            c.share_docker(False)
            wait_for(lambda:ask('docker')=='')
            assert 'Cove=61-Live' in ask('view')
            print('PASS Python Docker readings, engine outage and opt-out on Windows',flush=True)
            a.close()
            c.publish(metrics(85),5)
            ask('update')
            wait_for(lambda:loads(c).get('Lite')==78 and 'Cove=85-Live' in ask('view'))
            print('PASS independent updates without first peer',flush=True)
            ask('pause')
            assert ask('state')=='paused closed'
            finish()
            p=start()
            assert p.stdout.readline().strip()=='paused'
            assert ask('state')=='paused closed'
            ask('resume')
            assert ask('state')=='active closed'
            finish()
            p=start()
            invite=p.stdout.readline().strip()
            assert invite.startswith('127.0.0.2 ')
            c.publish(metrics(73),5)
            wait_for(lambda:loads(c).get('Lite')==55 and 'Cove=73-Live' in ask('view'))
            assert ask('state')=='active pending'
            ask('pause')
            assert ask('state')=='paused closed'
            ask('leave')
            assert not saved.exists()
            print('PASS protected membership reload and reconnect',flush=True)
        finally:
            finish()
            a.close()
            c.close()
if __name__=='__main__':trial(Path(sys.argv[1]))
