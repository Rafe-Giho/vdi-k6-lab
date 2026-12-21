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


def load_scope(path, live):
    cfg = json.loads(path.read_text(encoding='utf-8-sig'))
    patterns = dict(region=r'[a-z]{2}-[a-z0-9-]+-\d+', tenant=r'[a-z][a-z0-9-]{2,62}',
                    prefix=r'[a-zA-Z][a-zA-Z0-9_]{0,31}', group=r'[\w -]{1,64}',
                    domain=r'[A-Za-z0-9_-]{1,64}', pool=r'[\w-]{1,128}', compartment=r'[\w-]{1,128}',
                    poolId=r'ocid1\.desktoppool\.oc1\.[a-z0-9-]+\.[a-z0-9]+',
                    compartmentId=r'ocid1\.compartment\.oc1\.\.[a-z0-9]+',
                    domainId=r'ocid1\.domain\.oc1\.[a-z0-9.-]+', groupId=r'[a-f0-9]{32}',
                    host=r'idcs-[a-f0-9]{32}\.identity\.oraclecloud\.com', pdfSha256=r'(?:[a-f0-9]{64})?')
    for name, pat in patterns.items():
        if not isinstance(cfg.get(name),str) or not re.fullmatch(pat, cfg[name]) or '__' in cfg[name]:
            raise ValueError('scope.json 항목을 확인하세요. '+name)
    if cfg['poolId'].split('.')[3] != cfg['region'] or live and cfg['poolId'].endswith('.example'):
        raise ValueError('scope.json에 실제 풀 ID와 해당 리전을 입력하세요.')
    return cfg


def branding(folder):
    brand = folder/'branding.json'
    if not brand.is_file(): brand = HERE/'examples/branding.json'
    style = json.loads(brand.read_text(encoding='utf-8-sig'))
    title = style.get('title','VDI k6 Lab')
    if not re.fullmatch(r'[\w가-힣 .()-]{1,64}',title):
        raise ValueError('Invalid title')
    logo = ''
    if style.get('logo','none') != 'none':
        logo_file = folder/'logo.jpg'
        if not logo_file.is_file() and style['logo'] != 'custom':
            logo_file = HERE/'examples/logo.jpg'
        data = base64.b64encode(logo_file.read_bytes()).decode()
        logo = f'<img src="data:image/jpeg;base64,{data}" alt="" width="946" height="472">'
    return title, logo


def operator_password(folder):
    custom = folder/'operator.txt'
    password = custom.read_text(encoding='utf-8-sig').rstrip('\r\n') if custom.is_file() else ''
    if password:
        if not 12<=len(password.encode())<=64 or not password.isascii() or not password.isprintable():
            raise ValueError('operator.txt에 출력 가능한 ASCII 문자 12~64자를 입력하세요.')
    return password


def validate_inputs(cfg, folder):
    users = json.loads((folder/'accounts.json').read_text(encoding='utf-8-sig'))['users']
    allowed = {f"{cfg['prefix']}{i:02d}" for i in range(1,111)}
    if not isinstance(users, list) or not users:
        raise ValueError('accounts.json에 시험 계정을 한 명 이상 입력하세요.')
    for i, user in enumerate(users, 1):
        if not isinstance(user, dict) or user.get('id') not in allowed:
            raise ValueError(f'accounts.json의 {i}번째 아이디와 중복 여부를 확인하세요.')
        allowed.remove(user['id'])
        if not isinstance(user.get('pw'), str) or not user['pw'].strip():
            raise ValueError(f'accounts.json의 {i}번째 비밀번호가 비어 있습니다.')
    pdf = folder/'reference.pdf'
    if cfg['pdfSha256']:
        digest = hashlib.sha256()
        with pdf.open('rb') as stream:
            for block in iter(lambda: stream.read(1024*1024), b''):
                digest.update(block)
        if digest.hexdigest() != cfg['pdfSha256']:
            raise ValueError('reference.pdf와 scope.json의 pdfSha256 값이 다릅니다.')
    elif pdf.exists():
        raise ValueError('reference.pdf를 사용하려면 scope.json에 pdfSha256을 입력하세요.')
    return len(users)


def check_local():
    folder = HERE/'input'
    try:
        cfg = load_scope(folder/'scope.json', True)
        branding(folder/'ui')
        operator_password(folder/'ui')
        total = validate_inputs(cfg, folder)
    except FileNotFoundError as error:
        raise SystemExit(f'입력 파일을 찾을 수 없습니다. {Path(error.filename).name}')
    except (json.JSONDecodeError, KeyError, AttributeError, TypeError):
        raise SystemExit('input 폴더의 JSON 형식과 필수 항목을 확인하세요.')
    except ValueError as error:
        raise SystemExit(str(error))
    print(f'입력 파일 형식 및 계정 {total}개 확인 완료 · OCI 연결 및 로그인은 수행하지 않았습니다.')


def configure():
    port = os.getenv('LAB_PORT', '8787')
    if not port.isascii() or not port.isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError('LAB_PORT must be a TCP port number')
    path = Path('/scope.json') if LIVE else HERE / 'scope.example.json'
    cfg = load_scope(path, LIVE)
    title, logo = branding(Path('/branding'))
    tokens = dict(TITLE=title, LOGO=logo, LIVE_MODE=str(LIVE).lower(),
                  VERSION=os.getenv('LAB_VERSION', 'dev'), POOL_ID=cfg['poolId'], POOL_KEY=key(cfg['poolId']), COMP_KEY=key(cfg['compartmentId']),
                  POOL=cfg['pool'], GROUP=cfg['group'], DOMAIN=cfg['domain'], TENANT=cfg['tenant'],
                  REGION=cfg['region'], PREFIX=cfg['prefix'], COMP=cfg['compartment'],
                  ORIGIN=f'https://localhost:{int(port)}', PDF_HASH=cfg['pdfSha256'],
                  RESIZE=os.getenv('LAB_RESIZE', 'shinkiho/vdi-k6-browser:2.4.0-x11.1'),
                  BROWSER=os.getenv('LAB_BROWSER', 'grafana/k6:2.4.0-with-browser'))
    for field in ('RESIZE', 'BROWSER'):
        if not re.fullmatch(r'[a-z0-9._-]+/[a-z0-9._-]+:[\w.-]+', tokens[field]):
            raise ValueError('Invalid worker image: '+field)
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
    password = operator_password(Path('/branding'))
    if password:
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
        validate_inputs(cfg, INPUT)
        subprocess.run([sys.executable,HERE/'clock_check.py'],check=True)
        subprocess.run(['docker','network','inspect','vdi-k6-browsers'],stdout=subprocess.DEVNULL,check=True)
    os.environ.update(HW_K6_RUNNER='1', OCI_CLI_AUTH='instance_principal',
                      OCI_CLI_CONFIG_FILE=str(system/'oci.conf'), OCI_CLI_SUPPRESS_FILE_PERMISSIONS_WARNING='True')
    os.chdir(WORK/'k6')
    os.umask(0o077)
    os.execv(sys.executable,[sys.executable,'portal/agent.py'])


if __name__ == '__main__':
    role = sys.argv[1]
    if role == 'check':
        check_local()
        raise SystemExit(0)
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
