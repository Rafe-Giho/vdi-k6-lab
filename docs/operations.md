# 설정과 운영

[처음으로](../README.md) · [이미지 목록](images.md) · [검증 절차](verification.md)

`bash lab.sh start`는 **로컬 확인용**, `bash lab.sh live`는 **실제 OCI 접속용**입니다. 명령을 실행하는 위치는 저장소 최상위입니다. 서비스 모드를 바꾸거나 설정을 적용하면 컨테이너가 다시 만들어집니다. 실행 중인 시험과 유지 세션을 먼저 종료하세요.

## 접속과 포트

포털과 Grafana는 같은 HTTPS 주소와 로그인 정보를 씁니다. 처음 접속할 때 브라우저에서 받은 인증서의 SHA-256 지문과 다음 명령의 결과를 비교하세요.

```bash
docker compose exec -T proxy cat /cert/server.crt | openssl x509 -noout -fingerprint -sha256
bash lab.sh password
```

원격 VM에서는 PC의 터미널에 다음 터널을 열고 [https://localhost:8787](https://localhost:8787)로 접속합니다. `VM주소`와 계정은 실제 환경에 맞춥니다.

```bash
ssh -N -L 8787:127.0.0.1:8787 ubuntu@VM주소
```

포트를 바꾸려면 저장소의 `.env`에 다음 한 줄을 설정합니다. 설정한 포트는 브라우저 주소, 요청 출처 검사와 Grafana 링크에 함께 적용됩니다. SSH 터널을 쓰는 경우 양쪽 포트를 모두 같은 값으로 맞추세요.

```dotenv
LAB_PORT=8788
```

서로 다른 배포본은 프로젝트 이름과 포트를 분리하면 오프라인에서 함께 볼 수 있습니다. 같은 저장소를 두 번 띄울 때는 복사본의 `.env`에 `COMPOSE_PROJECT_NAME=lab-preview`도 지정하세요. 실제 부하 시험용 VM은 전용으로 사용하세요.

## 시험 대상과 계정

`bash lab.sh init`은 없는 파일만 만듭니다. **`input/`은 Git과 Docker 빌드에서 제외됩니다.** 여기에 입력한 비밀번호는 평문 파일에 남으므로 운영자만 읽도록 관리하세요. 설정 예시와 소스, 공유용 이미지에는 암호를 넣지 마세요.

| 파일 | 설정 방법 |
|---|---|
| `input/ui/operator.txt` | 포털 암호 한 줄. 출력 가능한 ASCII 12~64자. 비워 두면 최초에 자동 생성하고 이후에는 이전 값을 유지합니다. 변경 후 서비스를 다시 시작합니다. |
| `input/ui/branding.json` | title에 화면 제목을 입력합니다. logo를 custom으로 바꾸고 같은 폴더에 logo.jpg를 넣으면 로고가 바뀝니다. none은 로고를 숨깁니다. |
| `input/scope.json` | region, tenant, domain, compartment, group, pool 이름과 각 ID, IAM 도메인 host, 계정 prefix를 입력합니다. host는 https:// 없이 입력합니다. poolId 리전과 region이 같아야 합니다. |
| `input/accounts.json` | users의 id와 pw를 입력합니다. `python3 accounts.py`로 공통 암호 또는 계정별 암호를 화면에 보이지 않게 입력할 수 있습니다. prefix 뒤에 01~110이 붙습니다. 시험할 계정만 남기고 빈 암호는 모두 채웁니다. |
| `input/reference.pdf` | 6번 시험용 500쪽 이상 PDF. `sha256sum input/reference.pdf`의 해시만 scope.json의 pdfSha256에 입력합니다. 생략 시 파일을 두지 않고 해시는 빈 문자열로 둡니다. |

설정 변경은 시험을 종료하고 유지 세션을 해제한 뒤 적용하세요. `bash lab.sh start`는 오프라인 모드로, `bash lab.sh live`는 실제 시험 모드로 컨테이너를 다시 만듭니다. 다시 빌드할 필요는 없습니다. 내부 통신 토큰과 TLS 개인키는 초기화 컨테이너가 생성해 볼륨에 저장합니다. SSH 개인키는 사용자의 SSH 클라이언트에서만 사용합니다.

```bash
bash lab.sh init
# input/scope.json의 대상과 prefix를 먼저 설정합니다.
python3 accounts.py
bash lab.sh check
```

`check`는 파일 형식, 풀 ID와 리전, 계정 범위와 중복, 암호 입력 여부, PDF 해시를 로컬에서 확인합니다. OCI 권한, 계정 로그인, PDF 내용과 페이지 수는 검사하지 않습니다. 샘플 그대로라면 실제 시험용 값이 없으므로 검사에서 중단됩니다. 이때도 `start`로 화면을 볼 수 있습니다.

## 실제 OCI 시험

- 전용 OCI Linux VM에서 NTP 동기화와 Docker의 iptables 백엔드를 확인합니다. 실행기만 Docker 소켓을 사용하며 이 권한은 호스트 관리 권한과 같습니다. 신뢰할 수 있는 VM에서만 사용하세요.
- 인증은 OCI 인스턴스 주체를 사용합니다. 동적 그룹과 IAM 정책으로 시험 대상 구획의 풀, 데스크톱, 인스턴스, 작업 요청, 모니터링 지표와 IAM 도메인 및 그룹 구성원을 조회할 수 있도록 준비합니다. 대상 계정에는 전용 데스크톱 풀 접속 권한이 필요합니다. 기존 자동화는 추가 MFA 입력이 없는 로그인과 한국어 Windows·Edge 화면을 전제로 합니다.
- 로그인만으로 새 VDI가 할당될 수 있습니다. 처음에는 기할당 사용자 한 명으로 점검합니다. 전원 조작과 삭제는 기본 차단됩니다. 필요한 경우에만 별도 IAM 권한과 `compose.live.yaml`의 ALLOW_POWER 또는 ALLOW_DELETE를 검토합니다. 삭제 허용 시 4번의 상태 복구 경로에서도 할당 제거가 가능하므로 주의하세요.
- 브라우저에서 VM 메타데이터에 접근하지 못하도록 전용 브리지에 다음 규칙을 적용합니다. 이 규칙은 호스트 재부팅 후에도 유지해야 합니다. 실행 전 스크립트가 규칙을 검사합니다.

```bash
chmod -R go-rwx input
sudo iptables -w -C DOCKER-USER -i br-k6load -d 169.254.169.254 -j REJECT || \
  sudo iptables -w -I DOCKER-USER 1 -i br-k6load -d 169.254.169.254 -j REJECT
bash lab.sh check
bash lab.sh live
docker compose logs --tail 30 runner
```

화면에서 대상 풀과 할당 상태를 확인하고 계정을 선택한 뒤 직접 시작합니다. 기본값은 자동 연속 실행하지 않습니다. 이 도구의 수치와 점수는 내장된 시험 시나리오 기준입니다. 다른 시험에서는 화면 배치와 판정 기준을 먼저 검토하세요.

## 시험별 준비

| 번호 | 운영자가 확인할 사항 |
| --- | --- |
| 1 | 처음 할당될 때 걸린 시간까지 첫 회에 반영됩니다. 기할당 조건과 신규 할당 조건을 구분해 기록하세요. |
| 2 | Xvfb, Openbox, xdotool이 가상 화면에서 실제 Chromium 창을 조작합니다. 동기화 시간과 화면 깨짐·깜박임을 별도로 확인하세요. |
| 3 | 사용자가 외부 포털에서 셀프 복구를 요청합니다. OCI에서 보이는 재기동·재연결 시간과 사용자가 체감한 전체 시간은 구분해 기록합니다. |
| 4 | 100명 동시 로그인은 기존 할당 상태를 먼저 확인합니다. 분산 실행과 일부 사용자 예비시험은 별도로 기록합니다. 포털은 평균과 실패율을 보여주며, [채점 함수](../k6/score.py)의 만점 조건은 실패 0건과 전원 15초 이내입니다. 평균만 보고 만점으로 판단하지 마세요. |
| 5 | 기본 연결을 확인한 뒤 미할당 계정 한 명을 추가합니다. 신규 할당 기록으로 VM 복제 여부까지 단정할 수 없습니다. |
| 6 | 1대에서 치지직 지정 영상과 PDF 표지·500쪽을 먼저 대조합니다. 1440×900, Edge 100% 배율, 분할 배치와 바로가기 위치를 [화면 설정](../k6/media.local.json), [판독 코드](../k6/media.js), [검증 규칙](../shared/common.py)과 맞춥니다. |
| 7 | 기존 대역폭 기록을 분석합니다. 신규 부하 실행 메뉴는 제공하지 않습니다. |
| 8~10 | 통제 정책과 이미지 변경은 담당자가 수동으로 시연하고 결과를 별도로 남깁니다. |

대규모 시험은 VM의 CPU·메모리·디스크 여유를 확인하며 인원을 늘리세요. 일시 컨테이너의 공유 메모리 상한은 사용자당 192 MiB, 최소 512 MiB입니다.

## 이미지 보관과 복원

인터넷이 되는 PC에서 같은 버전의 소스와 이미지 6개를 준비합니다. `save`는 지정한 파일이 이미 있으면 덮어쓰지 않습니다.

```bash
bash lab.sh pull
bash lab.sh images
bash lab.sh save images.tar
sha256sum images.tar > images.tar.sha256
```

다른 VM으로 같은 버전의 소스와 `images.tar`, `images.tar.sha256`을 옮긴 다음 실행합니다. 별도 관리하는 운영자 입력 파일은 공유용 소스 묶음에 넣지 마세요.

```bash
sha256sum -c images.tar.sha256
bash lab.sh load images.tar
bash lab.sh start
bash lab.sh test
```

`load`는 이미지의 이름과 태그가 Compose 목록과 일치하는지 먼저 확인합니다. 복원 시 `input/.airgap`을 만들고 레지스트리에서 추가로 가져오지 않습니다. `bash lab.sh pull`이 성공하면 레지스트리를 다시 사용합니다. 이미지 반입 후에도 실제 시험에는 OCI와 대상 영상에 대한 네트워크 연결이 필요합니다.

기존 1.0.0에서 올릴 때는 **같은 프로젝트 이름과 볼륨**을 사용하고 `input/`을 보존합니다. 새 버전의 `pull` 또는 `load`를 먼저 마친 후 `start`로 오프라인 확인부터 진행하세요. 1.0.0의 이미지 파일은 해당 버전의 소스와 함께 보관하세요.

## 결과 내보내기

포털 **시험 결과**에서 번호별 증적과 CSV를 내려받거나 실행기가 가동 중일 때 원본과 분석 결과를 복사합니다. 내려받은 파일에는 계정 정보나 시험 화면이 포함될 수 있습니다.

```bash
docker compose cp runner:/work/k6/시험결과 ./시험결과
docker compose cp runner:/work/k6/분석결과 ./분석결과
bash lab.sh stop
```

결과, 운영자 암호와 내부 인증 정보를 유지하려면 볼륨을 삭제하지 마세요. Prometheus의 지표 보관 기간은 14일입니다.

## 문제 해결

| 증상 | 먼저 확인할 사항 |
| --- | --- |
| 포털이 열리지 않음 | `docker compose ps -a`에서 `init`은 종료 코드 0, `portal`은 healthy인지 확인합니다. `docker compose logs --tail 30 init portal runner proxy`로 시작 오류를 확인합니다. |
| 로그인 실패 | 아이디는 `operator`입니다. `bash lab.sh password`는 현재 포털이 사용하는 값을 출력합니다. |
| 실행이 차단됨 | 기본 모드에서는 정상입니다. 실제 시험에서는 `localhost` 이름과 포트, `check` 결과 및 실행기 상태를 확인합니다. |
| 대시보드에 측정 대기 표시 | 아직 시험 전이라면 정상입니다. 수집 연결은 `bash lab.sh test`로 확인합니다. |
| 오프라인에서 이미지 누락 | `bash lab.sh images`와 반입한 릴리스를 비교하세요. 같은 버전의 소스와 묶음으로 다시 복원합니다. |

## 소스 구조

- [Compose](../compose.yaml), [실제 시험용 추가 설정](../compose.live.yaml), [오프라인 추가 설정](../compose.offline.yaml), [배포 도구](../lab.sh)
- [실행기](../k6/portal/agent.py), [부하 조정](../k6/run.py), [세션 유지](../k6/lease_worker.py), [브라우저](../k6/worker.py), [판정](../k6/score.py)
- [포털](../app/index.html), [API](../app/server.py), [Grafana 생성기](../app/dashboard.py), [보고서](../shared/proof.py)
- [이미지 빌드](../Dockerfile), [X11 브라우저](../Dockerfile.resize), [입력 검사와 초기화](../bootstrap.py), [Python 의존성](../requirements.txt)
- [상태 점검](../tests/portal.py), [시나리오 구성 검사](../tests/offline.py), [가상 화면 검사](../tests/resize.py)

소스를 수정한 뒤에는 `bash lab.sh build`로 코어 이미지와 X11 브라우저를 빌드할 수 있습니다. 베이스 이미지 및 OS 패키지와 Python 의존성을 받으려면 네트워크 연결이 필요합니다.
