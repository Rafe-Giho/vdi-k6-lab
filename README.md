# VDI k6 Lab

OCI Secure Desktops의 Windows VDI를 k6 Browser로 시험합니다. 한 대의 Linux VM에서 한국어 포털, 실행기, Prometheus, Grafana와 HTTPS 프록시를 Docker Compose로 구동합니다. 시험마다 브라우저 컨테이너를 만들며, 4·5·6번은 이미 열어 둔 세션도 사용할 수 있습니다.

## 1. 포털부터 열기

Linux amd64 환경에 Docker Engine과 Compose v2 이상, Bash, Python 3, curl을 준비합니다. 로컬 확인은 WSL과 Docker Desktop에서도 가능합니다. 기본 모드는 OCI 요청이나 부하를 발생시키지 않습니다.

```bash
git clone https://github.com/Rafe-Giho/vdi-k6-lab.git
cd vdi-k6-lab
bash lab.sh init
bash lab.sh pull
bash lab.sh start
bash lab.sh password
bash lab.sh test
```

[https://localhost:8787](https://localhost:8787)에 사용자 **operator**와 출력된 암호로 접속합니다. 자체 서명 인증서가 생성됩니다. 처음 접속할 때는 `docker compose exec -T proxy cat /cert/server.crt | openssl x509 -noout -fingerprint -sha256` 결과를 확인합니다. 원격 VM에서는 PC에서 `ssh -N -L 8787:127.0.0.1:8787 ubuntu@VM주소`로 터널을 열고 같은 주소를 사용합니다. 포털의 Origin 검사가 있어 호스트 이름과 포트를 유지합니다. 동시에 두 환경을 쓸 때는 VM을 분리합니다.

[전체 현황](https://localhost:8787/grafana/d/lab-k6/) · [사용자 경험](https://localhost:8787/grafana/d/lab-ux/) · [시험별 상세](https://localhost:8787/grafana/d/lab-run/)

## 2. 다음 시험의 환경과 비밀번호 설정

`bash lab.sh init`은 없는 파일만 만듭니다. 아래 파일은 PC나 VM의 **input/** 안에서 수정합니다. 이 디렉터리는 Git과 Docker 빌드에서 제외됩니다. 암호가 평문으로 저장되므로 파일 접근을 운영자에게만 허용하고 다른 사람에게 전달하지 마세요.

| 파일 | 설정 방법 |
|---|---|
| `input/ui/operator.txt` | 포털 암호 한 줄. 출력 가능한 ASCII 12~64자. 비워 두면 최초에 자동 생성하고 이후에는 이전 값을 유지합니다. 변경 후 서비스를 다시 시작합니다. |
| `input/ui/branding.json` | title에 화면 제목을 입력합니다. logo를 custom으로 바꾸고 같은 폴더에 logo.jpg를 넣으면 로고가 바뀝니다. none은 로고를 숨깁니다. |
| `input/scope.json` | region, tenant, domain, compartment, group, pool 이름과 각 ID, IAM 도메인 host, 계정 prefix를 입력합니다. host는 https:// 없이 입력합니다. poolId 리전과 region이 같아야 합니다. |
| `input/accounts.json` | users의 id와 pw를 입력합니다. `python3 accounts.py`로 공통 암호 또는 계정별 암호를 화면에 보이지 않게 입력할 수 있습니다. prefix 뒤에 01~110이 붙습니다. 계정이 일부만 있으면 JSON에 해당 계정만 남깁니다. |
| `input/reference.pdf` | 6번 시험용 500쪽 이상 PDF. `sha256sum input/reference.pdf`의 해시만 scope.json의 pdfSha256에 입력합니다. 생략 시 파일을 두지 않고 해시는 빈 문자열로 둡니다. |

설정 변경은 시험을 종료하고 유지 세션을 해제한 뒤 적용하세요. `bash lab.sh start`는 오프라인 모드로, `bash lab.sh live`는 실제 시험 모드로 컨테이너를 다시 만듭니다. 다시 빌드할 필요는 없습니다. 내부 통신 토큰과 TLS 개인키는 초기화 컨테이너가 생성해 볼륨에 저장합니다. SSH 개인키는 사용자의 SSH 클라이언트에서만 사용합니다.

## 3. 실제 OCI 시험

- 전용 OCI Linux VM에서 NTP 동기화와 Docker의 iptables 백엔드를 확인합니다. 실행기만 Docker 소켓을 사용하며 이 권한은 호스트 관리 권한과 같습니다. 신뢰할 수 있는 VM에서만 사용하세요.
- 인증은 OCI 인스턴스 주체를 사용합니다. 동적 그룹과 IAM 정책으로 시험 대상 구획의 풀, 데스크톱, 인스턴스, 작업 요청, 모니터링 지표와 IAM 도메인 및 그룹 구성원을 조회할 수 있도록 준비합니다. 대상 계정에는 전용 데스크톱 풀 접속 권한이 필요합니다. 기존 자동화는 추가 MFA 입력이 없는 로그인과 한국어 Windows·Edge 화면을 전제로 합니다.
- 로그인만으로 새 VDI가 할당될 수 있습니다. 처음에는 기할당 사용자 한 명으로 점검합니다. 전원 조작과 삭제는 기본 차단됩니다. 필요한 경우에만 별도 IAM 권한과 `compose.live.yaml`의 ALLOW_POWER 또는 ALLOW_DELETE를 검토합니다. 삭제 허용 시 4번의 상태 복구 경로에서도 할당 제거가 가능하므로 주의하세요.
- 브라우저에서 VM 메타데이터에 접근하지 못하도록 전용 브리지에 다음 규칙을 적용합니다. 이 규칙은 호스트 재부팅 후에도 유지해야 합니다. 실행 전 스크립트가 규칙을 검사합니다.

```bash
chmod -R go-rwx input
sudo iptables -w -C DOCKER-USER -i br-k6load -d 169.254.169.254 -j REJECT || \
  sudo iptables -w -I DOCKER-USER 1 -i br-k6load -d 169.254.169.254 -j REJECT
bash lab.sh live
docker compose logs --tail 30 runner
```

화면에서 대상 풀과 할당 상태를 확인하고 계정을 선택한 뒤 직접 시작합니다. 기본값은 자동 연속 실행하지 않습니다. 이 도구의 수치와 점수는 내장된 시험 시나리오 기준입니다. 다른 시험에서는 화면 배치와 판정 기준을 먼저 검토하세요.

| 항목 | 동작과 확인 사항 |
|---|---|
| 1 | 로그인 5회와 극값 제외 평균. 첫 할당 시 대기 시간도 포함합니다. |
| 2 | Xvfb, Openbox, xdotool로 최대화와 복원을 반복하고 해상도 변화를 판독합니다. |
| 3 | OCI 재가동 관측. 외부 셀프 복구 포털의 버튼 조작은 자동화하지 않습니다. |
| 4 | 동시 로그인, 실패 및 복구 집계, 작업 표시줄 확인. 선택에 따라 연결을 유지합니다. |
| 5 | 기본 연결을 확인한 뒤 추가 사용자를 투입합니다. 신규 할당과 실제 VM 복제는 구분합니다. |
| 6 | 치지직 지정 영상과 PDF 표지·500쪽을 대조합니다. 1440×900, Edge 100% 분할 배치와 바로가기 위치는 k6/media.local.json, k6/media.js, shared/common.py와 맞아야 합니다. |
| 7 | 기존 대역폭 결과 분석용 코드만 포함합니다. 새 부하 실행 메뉴는 없습니다. |

100명 시험은 Chromium을 다수 실행합니다. VM의 메모리, CPU와 디스크를 확인하며 인원을 점진적으로 늘리세요. 일시 컨테이너의 공유 메모리 상한은 사용자당 192 MiB, 최소 512 MiB입니다.

## 4. 보관과 재배포

```bash
# 소스 변경 후 로컬 빌드가 필요할 때
bash lab.sh build
# pull을 마친 PC에서 6개 이미지를 한 파일로 저장
bash lab.sh save images.tar
sha256sum images.tar > images.tar.sha256
# 다른 VM으로 소스 디렉터리와 두 파일을 옮긴 뒤
sha256sum -c images.tar.sha256
bash lab.sh load images.tar
bash lab.sh start
bash lab.sh test
```

이미지 로드 후에는 로컬 태그를 사용합니다. 실제 시험에는 OCI 접속과 영상 접근이 필요합니다. `bash lab.sh pull`로 다시 온라인 이미지 참조로 전환합니다. `bash lab.sh stop`은 컨테이너만 내리고 결과 볼륨을 유지합니다. 시험 종료 후 `docker compose cp runner:/work/k6/시험결과 ./시험결과`, `docker compose cp runner:/work/k6/분석결과 ./분석결과`로 원본과 보고서를 내려받을 수 있습니다. 운영자 암호와 결과를 유지하려면 볼륨을 삭제하지 마세요.

## 구성과 검증 범위

- [Compose](compose.yaml), [실제 시험용 추가 설정](compose.live.yaml), [오프라인 추가 설정](compose.offline.yaml), [배포 도구](lab.sh)
- [실행기](k6/portal/agent.py), [부하 조정](k6/run.py), [세션 유지](k6/lease_worker.py), [브라우저](k6/worker.py), [판정](k6/score.py)
- [포털](app/index.html), [API](app/server.py), [Grafana 생성기](app/dashboard.py), [보고서](shared/proof.py)
- [검증 스크립트](tests/smoke.sh)는 오프라인에서만 실행합니다. 5개 시나리오의 k6 구문 분석, 계정·풀 범위 검사, Chromium과 가상 디스플레이, 포털 인증과 실행 차단, 실행기 연결, Prometheus 및 대시보드를 검사합니다. 실제 VDI 접속·성능은 대상 환경에서 별도로 검증해야 합니다.
