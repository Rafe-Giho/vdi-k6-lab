"""Convert validated deployment settings to the constants used by isolated k6 scripts."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys

HERE = Path(__file__).parent
WORK = Path('/work')
LIVE = os.getenv('LIVE') == '1'
INPUT = Path('/run/input')
AUTH = Path('/auth')
BOARDS = Path('/boards')
CERT = Path('/cert')


def key(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def configure():
    path = Path('/scope.json') if LIVE else HERE / 'scope.example.json'
    cfg = json.loads(path.read_text(encoding='utf-8-sig'))
    brand = Path('/branding/branding.json')
    if not brand.is_file(): brand = HERE/'examples/branding.json'
    style = json.loads(brand.read_text(encoding='utf-8-sig'))
    title = style.get('title','VDI k6 Lab')
    if not re.fullmatch(r'[\w가-힣 .()-]{1,64}',title):
        raise ValueError('Invalid title')
    logo = ''
    if style.get('logo','none') != 'none':
        logo_file = Path('/branding/logo.jpg')
        if not logo_file.is_file(): logo_file = HERE/'examples/logo.jpg'
        data = base64.b64encode(logo_file.read_bytes()).decode()
        logo = f'<img src="data:image/jpeg;base64,{data}" alt="" width="946" height="472">'
    patterns = dict(region=r'[a-z]{2}-[a-z0-9-]+-\d+', tenant=r'[a-z][a-z0-9-]{2,62}',
                    prefix=r'[a-zA-Z][a-zA-Z0-9_]{0,31}', group=r'[\w -]{1,64}',
                    domain=r'[A-Za-z0-9_-]{1,64}', pool=r'[\w-]{1,128}', compartment=r'[\w-]{1,128}',
                    poolId=r'ocid1\.desktoppool\.oc1\.[a-z0-9-]+\.[a-z0-9]+',
                    compartmentId=r'ocid1\.compartment\.oc1\.\.[a-z0-9]+',
                    domainId=r'ocid1\.domain\.oc1\.[a-z0-9.-]+', groupId=r'[a-f0-9]{32}',
                    host=r'idcs-[a-f0-9]{32}\.identity\.oraclecloud\.com', pdfSha256=r'(?:[a-f0-9]{64})?')
    for name, pat in patterns.items():
        if not re.fullmatch(pat, cfg[name]) or '__' in cfg[name]:
            raise ValueError('Invalid scope field: '+name)
    if cfg['poolId'].split('.')[3] != cfg['region'] or LIVE and cfg['poolId'].endswith('.example'):
        raise ValueError('Check pool region and OCID')
    tokens = dict(TITLE=title, LOGO=logo, POOL_ID=cfg['poolId'], POOL_KEY=key(cfg['poolId']), COMP_KEY=key(cfg['compartmentId']),
                  POOL=cfg['pool'], GROUP=cfg['group'], DOMAIN=cfg['domain'], TENANT=cfg['tenant'],
                  REGION=cfg['region'], PREFIX=cfg['prefix'], COMP=cfg['compartment'],
                  ORIGIN='https://localhost:8787', PDF_HASH=cfg['pdfSha256'],
                  RESIZE='shinkiho/vdi-k6-browser:1.0.0', BROWSER='vdi-k6-offline/browser:2.4.0' if os.getenv('AIRGAP')=='1' else 'grafana/k6@sha256:3bf4f075f693201c0b884058fc3fb8a8b37ab574f4f3d54d1073feea69596a4e')
    token = re.compile(r'__('+'|'.join(tokens)+r')__')
    for folder in ['app','k6','shared']:
        for p in (HERE/folder).rglob('*'):
            if p.is_file():
                target = WORK / p.relative_to(HERE)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(token.sub(lambda match: tokens[match[1]], p.read_text()))
    for folder in ['app','k6/portal']:
        shutil.copytree(WORK/'shared', WORK/folder, dirs_exist_ok=True)
    return cfg


def initialize():
    for name, flag in [('home',''),('experience','--ux'),('trial','--run')]:
        raw = subprocess.check_output([sys.executable,WORK/'app/dashboard.py']+([flag] if flag else []))
        json.loads(raw)
        (BOARDS/(name+'.json')).write_bytes(raw)
    AUTH.mkdir(exist_ok=True)
    if not (AUTH/'relay').exists():
        (AUTH/'relay').write_text(secrets.token_hex(32))
    if not (CERT/'server.crt').exists():
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:3072','-days','365',
            '-keyout',CERT/'server.key','-out',CERT/'server.crt','-subj','/CN=localhost',
            '-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,stderr=subprocess.DEVNULL)
    custom = Path('/branding/operator.txt')
    password = custom.read_text(encoding='utf-8-sig').rstrip('\r\n') if custom.is_file() else ''
    if password:
        if not 12<=len(password.encode())<=64 or not password.isascii() or not password.isprintable():
            raise ValueError('Use 12-64 printable ASCII characters for operator.txt')
        (AUTH/'password').write_text(password+'\n')
    if not (AUTH/'password').exists():
        (AUTH/'password').write_text(secrets.token_urlsafe(24)+'\n')
    hashed = subprocess.check_output(['openssl','passwd','-apr1','-stdin'],input=(AUTH/'password').read_bytes())
    (CERT/'operator').write_bytes(b'operator:'+hashed)
    for path in AUTH.iterdir():
        path.chmod(0o600)


def runner(cfg):
    system = Path('/etc/hw-k6')
    system.mkdir(exist_ok=True)
    scope = {k: cfg[k] for k in ['pool','poolId','compartmentId','domainId','groupId','host']}
    scope['scopes'] = {cfg['compartment']: cfg['compartmentId']}
    (system/'scope.json').write_text(json.dumps(scope))
    (system/'oci.conf').write_text('[LAB_PROFILE]\nregion='+cfg['region']+'\n')
    if LIVE:
        users = json.loads((INPUT/'accounts.json').read_text(encoding='utf-8-sig'))['users']
        if not users or len({u['id'] for u in users})!=len(users) or any(not isinstance(u['pw'],str) or not u['pw'].strip() or not re.fullmatch(cfg['prefix']+r'(?:0[1-9]|[1-9]\d|10\d|110)',u['id']) for u in users):
            raise ValueError('Check input/accounts')
        if cfg['pdfSha256'] and hashlib.sha256((INPUT/'reference.pdf').read_bytes()).hexdigest()!=cfg['pdfSha256']:
            raise ValueError('Reference PDF mismatch')
        if not cfg['pdfSha256'] and (INPUT/'reference.pdf').exists():
            raise ValueError('Set pdfSha256 to enable the reference PDF')
        subprocess.run([sys.executable,HERE/'clock_check.py'],check=True)
        subprocess.run(['docker','network','inspect','vdi-k6-browsers'],stdout=subprocess.DEVNULL,check=True)
    os.environ.update(HW_K6_RUNNER='1', OCI_CLI_AUTH='instance_principal',
                      OCI_CLI_CONFIG_FILE=str(system/'oci.conf'), OCI_CLI_SUPPRESS_FILE_PERMISSIONS_WARNING='True')
    os.chdir(WORK/'k6')
    os.umask(0o077)
    os.execv(sys.executable,[sys.executable,'portal/agent.py'])


if __name__ == '__main__':
    role = sys.argv[1]
    cfg = configure()
    os.environ['CREDENTIALS_DIRECTORY'] = str(AUTH)
    if role == 'init':
        initialize()
    elif role == 'portal':
        os.environ['HW_K6_LOCAL'] = '1'
        os.execv(sys.executable,[sys.executable,WORK/'app/server.py'])
    elif role == 'runner':
        runner(cfg)
    elif role == 'test':
        os.execv(sys.executable,[sys.executable,HERE/'tests/offline.py'])
    else:
        raise ValueError(role)
