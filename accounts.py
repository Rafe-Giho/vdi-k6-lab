"""Write only to ignored runtime input, never to a source or image."""
from getpass import getpass
import json
import os
from pathlib import Path
import re
import tempfile

folder = Path(__file__).resolve().parent / "input"
prefix = json.loads((folder / "scope.json").read_text(encoding="utf-8-sig"))["prefix"]
if not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,31}",prefix):
    raise SystemExit("scope.json의 prefix를 확인하세요.")
count = int(input("계정 수 (1~110) "))
if not 1 <= count <= 110:
    raise SystemExit("계정 수를 확인하세요.")
password = getpass("공통 비밀번호 (계정마다 다르면 Enter) ")
users = []
for i in range(1,count+1):
    name = f"{prefix}{i:02d}"
    pw = password or getpass(name+" 비밀번호 ")
    if not pw:
        raise SystemExit("비밀번호가 비어 있습니다. 기존 파일을 유지합니다.")
    users.append(dict(id=name,pw=pw))
dest = folder / "accounts.json"
if dest.exists() and input("accounts.json을 교체할까요? [y/N] ").lower() != 'y':
    raise SystemExit("취소했습니다.")
with tempfile.NamedTemporaryFile(mode='w',dir=folder,delete=False,encoding='utf8') as f:
    json.dump(dict(users=users),f,ensure_ascii=False,indent=2)
os.replace(f.name,dest)
print(f"{len(users)}개 계정을 input/accounts.json에 저장했습니다.")
