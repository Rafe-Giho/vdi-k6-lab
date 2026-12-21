# VDI k6 Lab

**v1.0.1** · Linux amd64 · [Docker Hub](https://hub.docker.com/r/shinkiho/vdi-k6-lab/tags) · [변경 내역](CHANGELOG.md) · [MIT](LICENSE)

OCI Secure Desktops의 Windows VDI를 시험하고 로그인 시간, 해상도 변화, 동시 접속 수와 영상·PDF 작업 결과를 한곳에서 확인합니다. Linux VM 한 대에서 한국어 포털, k6 실행기와 모니터링 도구를 함께 구동합니다.

[아키텍처](#아키텍처) · [이미지 버전](#이미지-버전) · [화면 보기](#화면-보기) · [시험 항목](#시험-항목) · [설정과 운영](docs/operations.md) · [검증 범위](docs/verification.md)

## 빠른 시작

Docker Engine, Docker Compose v2 이상, Bash와 Python 3가 필요합니다. Windows에서는 Docker Desktop과 WSL 2의 Bash를 사용하세요. **기본 모드는 OCI에 접속하지 않습니다.** 시험 계정을 입력하지 않아도 화면과 브라우저를 점검할 수 있습니다.

```bash
git clone --branch v1.0.1 https://github.com/Rafe-Giho/vdi-k6-lab.git
cd vdi-k6-lab
bash lab.sh init
bash lab.sh pull
bash lab.sh start
bash lab.sh password
```

1. [포털 열기](https://localhost:8787)에서 자체 서명 인증서의 [지문을 확인](docs/operations.md#접속과-포트)합니다. 아이디는 **operator**이고 비밀번호는 마지막 명령이 출력합니다.
2. **시험 현황**에서 항목을 누르면 절차와 확인 항목이 나옵니다. **실행 설정**을 열어도 오프라인에서는 시험을 시작할 수 없습니다.
3. `bash lab.sh test`로 포털, 대시보드와 두 종류의 브라우저를 확인합니다. `bash lab.sh test --resize`는 창을 최대화하고 복원하는 시험을 각각 5회 추가합니다.
4. `bash lab.sh stop`으로 내립니다. 암호와 시험 결과가 든 볼륨은 유지됩니다.

다른 포트를 쓸 때는 저장소의 `.env`에 `LAB_PORT=8788`을 설정하고 다시 시작하세요. 실제 시험에 필요한 대상, 계정, 비밀번호와 PDF는 [운영 가이드](docs/operations.md)에 따라 **로컬 `input/`에서만** 지정합니다.

## 아키텍처

[![단일 VM의 시험 포털과 실행기, 브라우저, 모니터링 도구와 OCI 연결 흐름](docs/architecture.svg)](docs/architecture.svg)

- 운영자에게 공개되는 주소는 VM 내부의 `127.0.0.1`뿐입니다. 원격에서는 [SSH 터널](docs/operations.md#접속과-포트)을 사용합니다.
- 포털은 명령을 보관하고 실행기가 내부망에서 가져갑니다. `/agent`와 `/metrics`는 외부 프록시에서 차단합니다.
- 점선은 실제 시험 경로입니다. `live`에서 실행기만 Docker 소켓을 사용합니다. 브라우저는 시험 중에 생성되고 세션을 유지하는 경우 해제 시점까지 남습니다.

<details>
<summary>초기화와 서비스 간 통신 경로 자세히 보기</summary>

```mermaid
flowchart TB
    Operator["운영자 브라우저"] -->|"HTTPS · localhost"| N
    subgraph VM["Linux VM · Compose"]
        N["Nginx · TLS"] -->|"/"| P["시험 포털"]
        N -->|"/grafana/"| G["Grafana"]
        G -->|"지표 조회"| M["Prometheus"]
        M -->|"5초마다 /metrics"| P
        R["실행기"] -->|"상태 보고 · 작업 조회"| P
        R -->|"기록 저장"| D[("시험 결과")]
        I["초기화"] -->|"인증서와 인증 정보"| N
        I -->|"대시보드 3종"| G
        R -.->|"실제 시험 때 생성"| K["k6 Browser · Chromium"]
        R -.->|"창 크기 시험"| X["k6 Browser · X11"]
    end
    R -.->|"인스턴스 주체"| O["OCI API"]
    K -.-> V["Secure Desktops · Windows VDI"]
    X -.-> V
```

</details>

## 이미지 버전

`bash lab.sh images`는 현재 구성의 이미지 이름과 버전을 표시합니다. [해시 확인 방법](docs/images.md)으로 배포 파일의 일치 여부도 확인할 수 있습니다.

| 역할 | 이미지와 태그 |
| --- | --- |
| 초기화 · 포털 · 실행기 | `shinkiho/vdi-k6-lab:1.0.1` |
| 일반 브라우저 | `grafana/k6:2.4.0-with-browser` |
| 창 크기 시험 · X11 | `shinkiho/vdi-k6-browser:2.4.0-x11.1` |
| HTTPS 프록시 | `nginx:1.30.9-alpine` |
| 지표 수집 | `prom/prometheus:v3.17.0` |
| 대시보드 | `grafana/grafana:13.4.0` |

두 브라우저 모두 k6 2.4.0과 Chromium 156.0.8078.79를 사용합니다. `x11.1`은 Xvfb, Openbox, xdotool로 창을 제어하는 이미지의 첫 번째 빌드입니다.

## 화면 보기

이미지를 누르면 원본 크기로 볼 수 있습니다. 모두 오프라인으로 구동한 실제 화면입니다. 측정 대기 표시는 시험 기록이 없는 초기 상태입니다.

**시험 현황** · 항목별 절차, 실행 설정, 데스크톱 풀과 최근 기록을 한 화면에서 봅니다.

[![시험 현황과 1번 로그인 시간 절차](docs/screenshots/home.png)](docs/screenshots/home.png)

| k6 실행 콘솔 | 시험 결과 및 증적 |
| --- | --- |
| [![실행기 연결과 진행 기록](docs/screenshots/console.png)](docs/screenshots/console.png) | [![시험 번호 검색과 보고서 목록](docs/screenshots/results.png)](docs/screenshots/results.png) |
| **VDI 목록** | **BMT 환경 구성도** |
| [![데스크톱 상태와 관리 메뉴](docs/screenshots/inventory.png)](docs/screenshots/inventory.png) | [![시험 VM과 OCI의 연결 구조](docs/screenshots/environment.png)](docs/screenshots/environment.png) |

| [Grafana 전체 현황](https://localhost:8787/grafana/d/lab-k6/) | [사용자 경험](https://localhost:8787/grafana/d/lab-ux/) | [시험별 상세](https://localhost:8787/grafana/d/lab-run/) |
| --- | --- | --- |
| [![시나리오별 요약](docs/screenshots/lab-k6.png)](docs/screenshots/lab-k6.png) | [![창 크기와 사용자 복구](docs/screenshots/lab-ux.png)](docs/screenshots/lab-ux.png) | [![번호별 시험 상세](docs/screenshots/lab-run.png)](docs/screenshots/lab-run.png) |

## 시험 항목

| 번호 | 시험 내용 | 지원 범위 |
| --- | --- | --- |
| 1 | 로그인 시간 | 5회 중 최댓값과 최솟값을 제외한 3회 평균 |
| 2 | 해상도 동기화 | 최대화와 복원 각 5회, 화면 변화와 영상 검토 |
| 3 | 사용자 셀프 복구 | 외부 포털 조작은 수동, OCI 재기동과 재연결은 관측 |
| 4 | 동시 로그인 | 100명 구성, 평균 시간·15초 이내 인원·실패율과 접속 증적 |
| 5 | 추가 접속과 자동 증설 | 기존 100명 연결 확인 후 1명 추가, VM 복제 여부는 별도 확인 |
| 6 | 혼합 업무 부하 | 영상과 PDF 500쪽 확인, 1대 사전 점검과 100명 구성 |
| 7 | 세션별 대역폭 | 기존 기록 분석과 보고서 조회 |
| 8 | 반출입 통제 | 클립보드·파일 전송·화면 캡처 수동 시연 |
| 9·10 | 마스터 이미지와 라이브 배포 | 실제 시험 모드에서 OCI 풀로 이동하여 수동 확인 |

[항목별 준비 사항과 해석](docs/operations.md#시험별-준비) · [폐쇄망으로 옮기기](docs/operations.md#이미지-보관과-복원) · [소스 구조](docs/operations.md#소스-구조)

## 라이선스

직접 작성한 코드에는 [MIT 라이선스](LICENSE)를 적용합니다. 외부 소프트웨어와 컨테이너 이미지에는 각각의 라이선스가 적용됩니다.
